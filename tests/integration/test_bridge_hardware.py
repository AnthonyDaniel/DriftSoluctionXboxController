"""End-to-end hardware test: physical drift must disappear on the virtual pad.

Requires a connected controller and ViGEmBus. Run with ``pytest -m hardware``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from controller_fix.devices.xinput import ControllerState, XInputReader
from controller_fix.filters.engine import FilterEngine
from controller_fix.profiles.defaults import DEFAULT_PROFILES
from controller_fix.services.bridge import ControllerBridge
from controller_fix.virtual_controller import VgamepadController, VirtualControllerError


def wait_until(
    predicate: Callable[[], object | None],
    *,
    timeout: float = 3.0,
    interval: float = 0.02,
) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition was not met before the timeout")


@pytest.mark.hardware
def test_physical_drift_is_removed_on_the_virtual_pad() -> None:
    hid = pytest.importorskip("pywinusb.hid")
    if not hid.HidDeviceFilter(vendor_id=0x045E).get_devices():
        pytest.skip("no physical Xbox HID device (a virtual pad alone is not enough)")
    reader = XInputReader()
    physical_slots = reader.connected_indices()
    if not physical_slots:
        pytest.skip("no physical XInput controller connected")
    if len(physical_slots) < 2:
        pytest.skip("only the virtual pad is present; connect the physical controller")
    try:
        output = VgamepadController(
            vibration_sink=lambda left, right: reader.set_vibration(
                physical_slots[0], left, right
            )
        )
    except VirtualControllerError as exc:
        pytest.skip(str(exc))

    physical_slot = physical_slots[0]
    physical_before = reader.read(physical_slot)
    assert physical_before is not None
    if physical_before.left.magnitude <= 0.05:
        pytest.skip("controller is centered right now; leave it at rest with visible drift")

    bridge = ControllerBridge(
        reader,
        FilterEngine(DEFAULT_PROFILES["drift_repair"]),
        output,
        source_slot=physical_slot,
        poll_hz=250.0,
    )
    stop = threading.Event()
    thread = threading.Thread(target=bridge.run, args=(stop,), daemon=True)
    thread.start()
    try:
        virtual_slot = int(output.xinput_index)
        assert virtual_slot != physical_slot
        virtual_state = wait_until(
            lambda: _read_if_filtered(reader, virtual_slot),
            timeout=3.0,
        )
        assert isinstance(virtual_state, ControllerState)
        assert virtual_state.left.magnitude < 0.05

        physical_during = reader.read(physical_slot)
        assert physical_during is not None
        assert physical_during.left.magnitude > 0.05

        stop.set()
        thread.join(timeout=2.0)
        assert not thread.is_alive()

        neutral = wait_until(
            lambda: _read_neutral(reader, virtual_slot),
            timeout=2.0,
        )
        assert isinstance(neutral, ControllerState)
    finally:
        stop.set()
        thread.join(timeout=2.0)
        output.close()


def _read_if_filtered(reader: XInputReader, slot: int) -> ControllerState | None:
    state = reader.read(slot)
    if state is not None and state.left.magnitude < 0.05:
        return state
    return None


def _read_neutral(reader: XInputReader, slot: int) -> ControllerState | None:
    state = reader.read(slot)
    if (
        state is not None
        and state.left.magnitude < 0.05
        and state.right.magnitude < 0.05
        and state.left_trigger < 0.02
        and state.right_trigger < 0.02
    ):
        return state
    return None
