from __future__ import annotations

import threading

import pytest

from controller_fix.core.config import ControllerConfig, StickConfig
from controller_fix.devices.xinput import BUTTON_FLAGS, ControllerState, StickState, XInputError
from controller_fix.filters.engine import FilterEngine
from controller_fix.services.bridge import BridgeError, ControllerBridge
from controller_fix.virtual_controller.base import GamepadOutput


def button_mask(*names: str) -> int:
    return sum(flag for flag, name in BUTTON_FLAGS if name in names)


def make_state(
    lx: float = 0.0,
    ly: float = 0.0,
    rx: float = 0.0,
    ry: float = 0.0,
    lt: float = 0.0,
    rt: float = 0.0,
    buttons: tuple[str, ...] = (),
    packet: int = 1,
) -> ControllerState:
    return ControllerState(
        packet_number=packet,
        left=StickState(x=lx, y=ly),
        right=StickState(x=rx, y=ry),
        left_trigger=lt,
        right_trigger=rt,
        buttons=button_mask(*buttons),
    )


class QueueReader:
    def __init__(self, states: list[ControllerState]) -> None:
        self._states = list(states)

    def read(self, index: int) -> ControllerState | None:
        if not self._states:
            return None
        return self._states.pop(0)


class ErrorReader:
    def read(self, index: int) -> ControllerState | None:
        raise XInputError("device vanished")


class FakeOutput:
    def __init__(self) -> None:
        self.applied: list[GamepadOutput] = []
        self.neutrals = 0
        self.closed = False

    def apply(self, output: GamepadOutput) -> None:
        self.applied.append(output)

    def neutral(self) -> None:
        self.neutrals += 1

    def close(self) -> None:
        self.closed = True


class LoopReader:
    """Simulates reading the virtual pad's own last written report."""

    def __init__(self, initial: ControllerState, output: FakeOutput) -> None:
        self._initial = initial
        self._output = output

    def read(self, index: int) -> ControllerState | None:
        if not self._output.applied:
            return self._initial
        last = self._output.applied[-1]
        return ControllerState(
            packet_number=1,
            left=StickState(*last.left),
            right=StickState(*last.right),
            left_trigger=last.left_trigger,
            right_trigger=last.right_trigger,
            buttons=button_mask(*last.buttons),
        )


def build_bridge(
    reader: object,
    output: FakeOutput,
    *,
    radius: float = 0.2,
    source_slot: int = 0,
    feedback_frames: int = 30,
) -> ControllerBridge:
    engine = FilterEngine(ControllerConfig(left=StickConfig(radius=radius)))
    return ControllerBridge(
        reader,  # type: ignore[arg-type]
        engine,
        output,
        source_slot=source_slot,
        feedback_frames=feedback_frames,
    )


def test_step_applies_filtered_sticks_and_forwards_buttons() -> None:
    reader = QueueReader(
        [make_state(lx=0.6, lt=0.4, rt=0.1, buttons=("a", "start"))]
    )
    output = FakeOutput()
    bridge = build_bridge(reader, output)

    assert bridge.step() is True

    applied = output.applied[0]
    assert applied.left == pytest.approx((0.5, 0.0))
    assert applied.right == pytest.approx((0.0, 0.0))
    assert applied.left_trigger == pytest.approx(0.4)
    assert applied.right_trigger == pytest.approx(0.1)
    assert applied.buttons == frozenset({"a", "start"})
    assert bridge.stats.polls == 1


def test_disconnect_sends_neutral_and_reports() -> None:
    output = FakeOutput()
    bridge = build_bridge(QueueReader([]), output)

    assert bridge.step() is False
    assert output.neutrals == 1
    assert bridge.stats.disconnects == 1


def test_xinput_error_sends_neutral_and_raises() -> None:
    output = FakeOutput()
    bridge = build_bridge(ErrorReader(), output)

    with pytest.raises(BridgeError):
        bridge.step()
    assert output.neutrals == 1
    assert bridge.stats.errors == 1


def test_feedback_loop_is_detected() -> None:
    output = FakeOutput()
    reader = LoopReader(make_state(lx=0.6), output)
    bridge = build_bridge(reader, output, feedback_frames=3)

    bridge.step()
    with pytest.raises(BridgeError):
        for _ in range(10):
            bridge.step()
    assert output.neutrals >= 1


def test_engine_can_be_replaced_without_restarting() -> None:
    output = FakeOutput()
    reader = QueueReader([make_state(lx=0.6)])
    bridge = build_bridge(reader, output, radius=0.0)
    bridge.update_engine(
        FilterEngine(ControllerConfig(left=StickConfig(radius=0.2)))
    )

    bridge.step()

    assert output.applied[0].left == pytest.approx((0.5, 0.0))


def test_identity_filter_does_not_trigger_feedback_guard() -> None:
    states = [make_state(lx=0.5, ly=0.2) for _ in range(20)]
    output = FakeOutput()
    engine = FilterEngine(ControllerConfig())
    bridge = ControllerBridge(
        QueueReader(states),
        engine,
        output,
        source_slot=0,
        feedback_frames=3,
    )

    for _ in range(20):
        assert bridge.step() is True


def test_run_stops_immediately_when_event_is_set() -> None:
    output = FakeOutput()
    bridge = build_bridge(QueueReader([make_state(lx=0.6)]), output)
    stop = threading.Event()
    stop.set()

    stats = bridge.run(stop)

    assert stats.polls == 0
    assert output.neutrals >= 1


@pytest.mark.parametrize("slot", [-1, 4])
def test_invalid_source_slot_is_rejected(slot: int) -> None:
    with pytest.raises(ValueError):
        build_bridge(QueueReader([]), FakeOutput(), source_slot=slot)


@pytest.mark.parametrize("poll_hz", [0.0, 1001.0])
def test_invalid_poll_rate_is_rejected(poll_hz: float) -> None:
    with pytest.raises(ValueError):
        ControllerBridge(
            QueueReader([]),
            FilterEngine(ControllerConfig()),
            FakeOutput(),
            source_slot=0,
            poll_hz=poll_hz,
        )


def test_invalid_feedback_window_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_bridge(QueueReader([]), FakeOutput(), feedback_frames=0)


def test_close_neutralizes_and_closes_output() -> None:
    output = FakeOutput()
    bridge = build_bridge(QueueReader([]), output)

    bridge.close()

    assert output.neutrals >= 1
    assert output.closed is True
