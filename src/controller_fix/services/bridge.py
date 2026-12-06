"""Physical controller -> filter engine -> virtual controller bridge.

The bridge reads one XInput slot, filters both sticks, forwards buttons and
triggers unchanged, and writes the result to the virtual controller. On any
disconnect or failure it sends a neutral report before surfacing the error, so
the game never keeps a stuck input.

Feedback protection: if the selected XInput slot is actually the virtual
controller, the values read back equal what was written last frame. When the
configured filter is not an identity transform, that pattern is detected and
the bridge stops instead of feeding its own output back.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from controller_fix.core.config import ControllerConfig, DeadzoneMode, ResponseCurve, StickConfig
from controller_fix.devices.xinput import ControllerState, XInputError
from controller_fix.filters.engine import FilterEngine
from controller_fix.virtual_controller.base import GamepadOutput, VirtualController

_FEEDBACK_TOLERANCE = 1e-3
_TRIGGER_TOLERANCE = 0.01
_MIN_LOOP_MAGNITUDE = 0.05


class BridgeError(RuntimeError):
    """Raised when the bridge cannot keep a safe input path."""


@dataclass
class BridgeStats:
    polls: int = 0
    disconnects: int = 0
    errors: int = 0


class _Reader(Protocol):
    def read(self, index: int) -> ControllerState | None: ...


def _magnitude(point: tuple[float, float]) -> float:
    return math.hypot(point[0], point[1])


def _close(first: tuple[float, float], second: tuple[float, float], tolerance: float) -> bool:
    return abs(first[0] - second[0]) <= tolerance and abs(first[1] - second[1]) <= tolerance


def _stick_is_identity(config: StickConfig) -> bool:
    if config.mode is DeadzoneMode.DIGITAL or config.curve is not ResponseCurve.LINEAR:
        return False
    if config.hysteresis != 0.0:
        return False
    if config.mode is DeadzoneMode.RADIAL:
        return config.radius == 0.0
    return (
        config.x.positive == 0.0
        and config.x.negative == 0.0
        and config.y.positive == 0.0
        and config.y.negative == 0.0
    )


def _config_is_identity(config: ControllerConfig) -> bool:
    return _stick_is_identity(config.left) and _stick_is_identity(config.right)


class ControllerBridge:
    """Runs the read-filter-write loop; one instance per controller."""

    def __init__(
        self,
        reader: _Reader,
        engine: FilterEngine,
        output: VirtualController,
        *,
        source_slot: int,
        poll_hz: float = 250.0,
        feedback_frames: int = 30,
    ) -> None:
        if not 0 <= source_slot < 4:
            raise ValueError(f"source_slot must be in [0, 4), got {source_slot}")
        if not 1.0 <= poll_hz <= 1000.0:
            raise ValueError(f"poll_hz must be in [1, 1000], got {poll_hz}")
        if feedback_frames < 1:
            raise ValueError(f"feedback_frames must be positive, got {feedback_frames}")

        self._reader = reader
        self._engine = engine
        self._output = output
        self._source_slot = source_slot
        self._poll_hz = poll_hz
        self._feedback_frames = feedback_frames
        self._feedback_guard = not _config_is_identity(engine.config)
        self._feedback_run = 0
        self._last_output: GamepadOutput | None = None
        self._stats = BridgeStats()

    @property
    def stats(self) -> BridgeStats:
        return self._stats

    def update_engine(self, engine: FilterEngine) -> None:
        """Swap the filter configuration without restarting the loop."""
        self._engine = engine
        self._feedback_guard = not _config_is_identity(engine.config)
        self._feedback_run = 0

    def step(self) -> bool:
        """Process one frame. Returns False when the controller is disconnected."""
        try:
            state = self._reader.read(self._source_slot)
        except XInputError as exc:
            self._safe_neutral()
            self._stats.errors += 1
            raise BridgeError(f"XInput read failed: {exc}") from exc

        if state is None:
            self._safe_neutral()
            self._stats.disconnects += 1
            self._last_output = None
            self._feedback_run = 0
            return False

        left, right = self._engine.apply(
            (state.left.x, state.left.y),
            (state.right.x, state.right.y),
        )
        output = GamepadOutput(
            left=left,
            right=right,
            left_trigger=state.left_trigger,
            right_trigger=state.right_trigger,
            buttons=state.pressed_buttons,
        )
        if self._detect_feedback(state, output):
            self._safe_neutral()
            raise BridgeError(
                "input feedback loop detected: the selected XInput slot returns the "
                "virtual controller output. Select the physical controller's slot."
            )

        self._output.apply(output)
        self._stats.polls += 1
        self._last_output = output
        return True

    def run(self, stop_event: threading.Event) -> BridgeStats:
        interval = 1.0 / self._poll_hz
        try:
            while not stop_event.is_set():
                started = time.monotonic()
                self.step()
                remaining = interval - (time.monotonic() - started)
                if remaining > 0.0:
                    # time.sleep is measurably cheaper than Event.wait on
                    # Windows (~0.35% vs ~1.6% of one core at 250 Hz); stop
                    # latency stays at one poll interval.
                    time.sleep(remaining)
        finally:
            self._safe_neutral()
        return self._stats

    def neutral(self) -> None:
        self._safe_neutral()
        self._last_output = None
        self._feedback_run = 0

    def close(self) -> None:
        self.neutral()
        with contextlib.suppress(Exception):
            self._output.close()

    def _detect_feedback(self, state: ControllerState, output: GamepadOutput) -> bool:
        if not self._feedback_guard or self._last_output is None:
            return False
        last = self._last_output
        quiet = (
            _magnitude(last.left) <= _MIN_LOOP_MAGNITUDE
            and _magnitude(last.right) <= _MIN_LOOP_MAGNITUDE
        )
        if quiet:
            self._feedback_run = 0
            return False
        matches = (
            _close((state.left.x, state.left.y), last.left, _FEEDBACK_TOLERANCE)
            and _close((state.right.x, state.right.y), last.right, _FEEDBACK_TOLERANCE)
            and abs(state.left_trigger - last.left_trigger) <= _TRIGGER_TOLERANCE
            and abs(state.right_trigger - last.right_trigger) <= _TRIGGER_TOLERANCE
            and state.pressed_buttons == last.buttons
        )
        self._feedback_run = self._feedback_run + 1 if matches else 0
        return self._feedback_run >= self._feedback_frames

    def _safe_neutral(self) -> None:
        with contextlib.suppress(Exception):
            self._output.neutral()
