from __future__ import annotations

import threading

import pytest

from controller_fix.core.config import ControllerConfig, StickConfig
from controller_fix.devices.xinput import ControllerState, StickState
from controller_fix.filters.engine import FilterEngine
from controller_fix.services import session as session_module
from controller_fix.services.hidhide import GamingDevice, HideSnapshot
from controller_fix.services.session import ControllerSession
from controller_fix.virtual_controller.base import GamepadOutput


class FakeReader:
    def __init__(self, slots: list[int]) -> None:
        self.slots = slots

    def connected_indices(self) -> list[int]:
        return list(self.slots)


class FakeOutput:
    def __init__(self, index: int = 1) -> None:
        self.xinput_index = index
        self.frames: list[GamepadOutput] = []
        self.neutrals = 0
        self.closed = False

    def apply(self, output: GamepadOutput) -> None:
        self.frames.append(output)

    def neutral(self) -> None:
        self.neutrals += 1

    def close(self) -> None:
        self.closed = True


class FakeBridge:
    def __init__(self, *args: object, **kwargs: object) -> None:
        self.source_slot = kwargs["source_slot"]
        self.stop = threading.Event()
        self.engine = args[1]
        self.closed = False
        self.neutrals = 0

    def run(self, stop_event: threading.Event) -> None:
        while not stop_event.wait(0.01):
            pass

    def neutral(self) -> None:
        self.neutrals += 1

    def update_engine(self, engine: FilterEngine) -> None:
        self.engine = engine

    def close(self) -> None:
        self.closed = True


class FakeHidHide:
    def __init__(self, devices: list[GamingDevice]) -> None:
        self.devices = devices
        self.whitelisted: list[str] = []
        self.hidden: list[tuple[str, ...]] = []
        self.restored: list[HideSnapshot] = []

    def controller_devices(self) -> list[GamingDevice]:
        return self.devices

    def ensure_whitelisted(self, executable: object) -> None:
        self.whitelisted.append(str(executable))

    def hide(self, paths: tuple[str, ...]) -> HideSnapshot | None:
        if not paths:
            return None
        self.hidden.append(paths)
        return HideSnapshot(paths=paths, previous_active=False)

    def restore(self, snapshot: HideSnapshot) -> None:
        self.restored.append(snapshot)


def usb_device() -> GamingDevice:
    return GamingDevice(
        instance_path="HID\\VID_045E&PID_02FF&IG_00\\usb",
        base_container="USB\\VID_045E&PID_02EA\\serial",
        symbolic_link="\\\\?\\hid#usb",
        description="USB gamepad",
    )


def bluetooth_device() -> GamingDevice:
    return GamingDevice(
        instance_path="HID\\VID_045E&PID_0B20\\bt",
        base_container="BTHLE\\DEV_EC83504698B5\\serial",
        symbolic_link="\\\\?\\hid#bt",
        description="Bluetooth gamepad",
    )


@pytest.fixture(autouse=True)
def no_state_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_module, "save_snapshot", lambda snapshot: None)
    monkeypatch.setattr(session_module, "clear_snapshot", lambda: None)
    monkeypatch.setattr(session_module, "load_snapshot", lambda: None)


def build_session(
    reader: FakeReader,
    output: FakeOutput,
    hidhide: FakeHidHide | None = None,
    bridges: list[FakeBridge] | None = None,
) -> ControllerSession:
    created = bridges if bridges is not None else []

    def bridge_factory(*args: object, **kwargs: object) -> FakeBridge:
        bridge = FakeBridge(*args, **kwargs)
        created.append(bridge)
        return bridge

    return ControllerSession(
        reader,
        ControllerConfig(left=StickConfig(radius=0.60), right=StickConfig(radius=0.05)),
        hidhide=hidhide,  # type: ignore[arg-type]
        output_factory=lambda **_: output,  # type: ignore[arg-type]
        bridge_factory=bridge_factory,  # type: ignore[arg-type]
        recover_state=False,
    )


def test_starts_bridge_for_physical_slot_and_hides_usb() -> None:
    reader = FakeReader([0, 1])
    output = FakeOutput(index=1)
    hidhide = FakeHidHide([usb_device(), bluetooth_device()])
    bridges: list[FakeBridge] = []
    session = build_session(reader, output, hidhide, bridges)

    status = session.tick()

    assert status.connected is True
    assert status.physical_slot == 0
    assert status.virtual_slot == 1
    assert status.bridge_running is True
    assert len(bridges) == 1
    assert bridges[0].source_slot == 0
    assert hidhide.hidden == [
        ("HID\\VID_045E&PID_02FF&IG_00\\usb", "HID\\VID_045E&PID_0B20\\bt")
    ]
    session.shutdown()


def test_hides_bluetooth_when_process_keeps_access() -> None:
    reader = FakeReader([0, 1])
    output = FakeOutput(index=1)
    hidhide = FakeHidHide([bluetooth_device()])
    session = build_session(reader, output, hidhide)

    session.tick()

    assert hidhide.hidden == [("HID\\VID_045E&PID_0B20\\bt",)]
    session.shutdown()


def test_disconnect_stops_bridge_but_keeps_physical_hidden() -> None:
    reader = FakeReader([0, 1])
    output = FakeOutput(index=1)
    hidhide = FakeHidHide([usb_device()])
    session = build_session(reader, output, hidhide)
    session.tick()

    reader.slots = [1]
    status = session.tick()

    assert status.connected is False
    assert status.bridge_running is False
    assert output.neutrals >= 1
    assert hidhide.restored == []
    session.set_enabled(False)
    assert len(hidhide.restored) == 1
    session.shutdown()


def test_disable_closes_virtual_pad_and_reenable_recreates_it() -> None:
    reader = FakeReader([0, 1])
    output = FakeOutput(index=1)
    session = build_session(reader, output)
    session.tick()

    session.set_enabled(False)
    assert output.closed is True
    assert session.tick().enabled is False

    session.set_enabled(True)
    status = session.tick()
    assert status.bridge_running is True
    session.shutdown()


class ProbeReader:
    """Returns the probe report only on slot 0, simulating a stale get_index()."""

    def connected_indices(self) -> list[int]:
        return [0]

    def read(self, slot: int) -> ControllerState | None:
        if slot != 0:
            return None
        return ControllerState(
            packet_number=1,
            left=StickState(0.137, -0.271),
            right=StickState(-0.319, 0.173),
            left_trigger=0.37,
            right_trigger=0.61,
            buttons=0,
        )


def test_handshake_finds_the_real_virtual_slot_not_get_index() -> None:
    output = FakeOutput(index=1)
    session = ControllerSession(
        ProbeReader(),  # type: ignore[arg-type]
        ControllerConfig(),
        hidhide=None,
        output_factory=lambda **_: output,  # type: ignore[arg-type]
        bridge_factory=lambda *a, **k: FakeBridge(*a, **k),  # type: ignore[arg-type]
        recover_state=False,
    )

    status = session.tick()

    assert status.virtual_slot == 0
    assert status.connected is False
    session.shutdown()


def test_virtual_pad_index_is_never_selected_as_physical() -> None:
    reader = FakeReader([1])
    output = FakeOutput(index=1)
    session = build_session(reader, output)

    status = session.tick()

    assert status.connected is False
    assert status.physical_slot is None
    session.shutdown()
