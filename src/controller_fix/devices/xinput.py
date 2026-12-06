"""XInput device access through ctypes.

XInput is the read path used by the Windows fallback: it needs no driver
installation and sees the controller through the Microsoft driver. Raw thumb
values are mapped to ``[-1, 1]`` without applying XInput's recommended
deadzones, because the filter engine needs the true hardware center.
"""

from __future__ import annotations

import ctypes
import math
import sys
from dataclasses import dataclass
from typing import Protocol, cast

ERROR_SUCCESS = 0
ERROR_DEVICE_NOT_CONNECTED = 1167
MAX_CONTROLLERS = 4

_DLL_NAMES = ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll")

BUTTON_FLAGS: tuple[tuple[int, str], ...] = (
    (0x0001, "dpad_up"),
    (0x0002, "dpad_down"),
    (0x0004, "dpad_left"),
    (0x0008, "dpad_right"),
    (0x0010, "start"),
    (0x0020, "back"),
    (0x0040, "left_thumb"),
    (0x0080, "right_thumb"),
    (0x0100, "left_shoulder"),
    (0x0200, "right_shoulder"),
    (0x1000, "a"),
    (0x2000, "b"),
    (0x4000, "x"),
    (0x8000, "y"),
)


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [
        ("dwPacketNumber", ctypes.c_uint32),
        ("Gamepad", XINPUT_GAMEPAD),
    ]


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [
        ("wLeftMotorSpeed", ctypes.c_ushort),
        ("wRightMotorSpeed", ctypes.c_ushort),
    ]


class _GetState(Protocol):
    def __call__(self, index: int, state: object) -> int: ...


class _SetState(Protocol):
    def __call__(self, index: int, vibration: object) -> int: ...


class XInputError(RuntimeError):
    """Raised when XInput reports an unexpected failure."""


class XInputUnavailableError(XInputError):
    """Raised when the XInput DLL cannot be loaded on this system."""


@dataclass(frozen=True, slots=True)
class StickState:
    x: float
    y: float

    @property
    def magnitude(self) -> float:
        return math.hypot(self.x, self.y)


@dataclass(frozen=True, slots=True)
class ControllerState:
    packet_number: int
    left: StickState
    right: StickState
    left_trigger: float
    right_trigger: float
    buttons: int

    @property
    def pressed_buttons(self) -> frozenset[str]:
        return frozenset(name for flag, name in BUTTON_FLAGS if self.buttons & flag)


def normalize_thumb(value: int) -> float:
    """Map a signed 16-bit thumb axis to ``[-1, 1]``."""
    return max(-1.0, min(1.0, value / 32767.0))


def normalize_trigger(value: int) -> float:
    """Map an 8-bit trigger value to ``[0, 1]``."""
    return max(0.0, min(1.0, value / 255.0))


def state_from_gamepad(packet_number: int, gamepad: XINPUT_GAMEPAD) -> ControllerState:
    return ControllerState(
        packet_number=packet_number,
        left=StickState(
            x=normalize_thumb(gamepad.sThumbLX),
            y=normalize_thumb(gamepad.sThumbLY),
        ),
        right=StickState(
            x=normalize_thumb(gamepad.sThumbRX),
            y=normalize_thumb(gamepad.sThumbRY),
        ),
        left_trigger=normalize_trigger(gamepad.bLeftTrigger),
        right_trigger=normalize_trigger(gamepad.bRightTrigger),
        buttons=gamepad.wButtons,
    )


class XInputReader:
    """Reads controller state from one of the four XInput slots."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise XInputUnavailableError("XInput is only available on Windows")
        self._get_state, self._set_state = self._load_functions()

    @staticmethod
    def _load_functions() -> tuple[_GetState, _SetState]:
        last_error: OSError | None = None
        for name in _DLL_NAMES:
            try:
                dll = ctypes.WinDLL(name)
            except OSError as exc:
                last_error = exc
                continue
            get_state = dll.XInputGetState
            get_state.argtypes = [ctypes.c_uint32, ctypes.POINTER(XINPUT_STATE)]
            get_state.restype = ctypes.c_uint32
            set_state = dll.XInputSetState
            set_state.argtypes = [ctypes.c_uint32, ctypes.POINTER(XINPUT_VIBRATION)]
            set_state.restype = ctypes.c_uint32
            return cast(_GetState, get_state), cast(_SetState, set_state)
        raise XInputUnavailableError(f"no XInput DLL could be loaded: {last_error}")

    def read(self, index: int) -> ControllerState | None:
        """Return the state for ``index`` or ``None`` when it is empty."""
        if not 0 <= index < MAX_CONTROLLERS:
            raise ValueError(f"XInput index must be in [0, {MAX_CONTROLLERS}), got {index}")
        state = XINPUT_STATE()
        result = self._get_state(index, ctypes.byref(state))
        if result == ERROR_DEVICE_NOT_CONNECTED:
            return None
        if result != ERROR_SUCCESS:
            raise XInputError(f"XInputGetState({index}) failed with code {result}")
        return state_from_gamepad(state.dwPacketNumber, state.Gamepad)

    def connected_indices(self) -> list[int]:
        return [index for index in range(MAX_CONTROLLERS) if self.read(index) is not None]

    def set_vibration(self, index: int, left: float, right: float) -> None:
        """Set physical motor speeds from normalized values in ``[0, 1]``."""
        if not 0 <= index < MAX_CONTROLLERS:
            raise ValueError(f"XInput index must be in [0, {MAX_CONTROLLERS}), got {index}")
        left_speed = round(max(0.0, min(1.0, left)) * 65535)
        right_speed = round(max(0.0, min(1.0, right)) * 65535)
        vibration = XINPUT_VIBRATION(
            wLeftMotorSpeed=left_speed,
            wRightMotorSpeed=right_speed,
        )
        result = self._set_state(index, ctypes.byref(vibration))
        if result != ERROR_SUCCESS:
            raise XInputError(f"XInputSetState({index}) failed with code {result}")
