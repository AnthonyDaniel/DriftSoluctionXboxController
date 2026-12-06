"""vgamepad backend (requires the signed ViGEmBus driver).

ViGEmBus is retired but remains the maintained-by-community, signed kernel
driver that every free virtual-controller tool on Windows uses. vgamepad is
only imported when this backend is instantiated, so the rest of the
application works without it.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

from controller_fix.virtual_controller.base import (
    GamepadOutput,
    VirtualControllerError,
)


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


class VgamepadController:
    """Sends reports to a virtual Xbox 360 controller through ViGEmBus."""

    def __init__(
        self,
        *,
        vibration_sink: Callable[[float, float], None] | None = None,
    ) -> None:
        try:
            import vgamepad
        except Exception as exc:  # PyInstaller may raise for a missing bundled DLL
            raise VirtualControllerError(
                "vgamepad or ViGEmClient.dll could not be loaded; install vgamepad "
                "or use the packaged build with its bundled DLLs"
            ) from exc

        self._vgamepad: Any = vgamepad
        self._vibration_sink = vibration_sink
        self._buttons: dict[str, Any] = {
            "dpad_up": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
            "dpad_down": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
            "dpad_left": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
            "dpad_right": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
            "start": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_START,
            "back": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
            "left_thumb": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB,
            "right_thumb": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB,
            "left_shoulder": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
            "right_shoulder": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
            "a": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_A,
            "b": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_B,
            "x": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_X,
            "y": vgamepad.XUSB_BUTTON.XUSB_GAMEPAD_Y,
        }
        try:
            self._pad: Any = vgamepad.VX360Gamepad()
        except Exception as exc:
            raise VirtualControllerError(
                "cannot create the virtual controller; install the signed ViGEmBus "
                "driver from https://github.com/nefarius/ViGEmBus/releases"
            ) from exc
        self._pressed: set[Any] = set()
        self._last_reported: GamepadOutput | None = None
        # ViGEmBus leaves a fresh target at uninitialized values and ignores an
        # all-zero first report, so a controlled non-zero report is required
        # before the neutral one. Verified on ViGEmBus 1.22 / Windows 11.
        self._pad.left_joystick_float(0.01, 0.01)
        self._pad.update()
        self.neutral()
        try:
            self._pad.register_notification(self._on_vibration)
        except Exception:
            # Vibration forwarding is optional; an older ViGEmBus may refuse it.
            self._vibration_sink = None

    @property
    def xinput_index(self) -> int:
        return int(self._pad.get_index())

    def _on_vibration(
        self,
        client: Any,
        target: Any,
        large_motor: int,
        small_motor: int,
        led_number: int,
        user_data: Any,
    ) -> None:
        sink = self._vibration_sink
        if sink is None:
            return
        # A disconnected physical pad raises XInputError here; the bridge
        # detects the disconnect on its next read and neutralizes.
        with contextlib.suppress(Exception):
            sink(large_motor / 255.0, small_motor / 255.0)

    def apply(self, output: GamepadOutput) -> None:
        # At rest a deadzone profile produces the same all-zero frame forever;
        # skipping the identical report keeps idle CPU near zero.
        if output == self._last_reported:
            return
        self._pad.left_joystick_float(
            _clamp(output.left[0], -1.0, 1.0),
            _clamp(output.left[1], -1.0, 1.0),
        )
        self._pad.right_joystick_float(
            _clamp(output.right[0], -1.0, 1.0),
            _clamp(output.right[1], -1.0, 1.0),
        )
        self._pad.left_trigger_float(_clamp(output.left_trigger, 0.0, 1.0))
        self._pad.right_trigger_float(_clamp(output.right_trigger, 0.0, 1.0))

        target = {self._buttons[name] for name in output.buttons if name in self._buttons}
        for button in target - self._pressed:
            self._pad.press_button(button)
        for button in self._pressed - target:
            self._pad.release_button(button)
        self._pressed = target
        self._pad.update()
        self._last_reported = output

    def neutral(self) -> None:
        self._pad.reset()
        self._pad.update()
        self._pressed.clear()
        self._last_reported = GamepadOutput(
            left=(0.0, 0.0),
            right=(0.0, 0.0),
            left_trigger=0.0,
            right_trigger=0.0,
            buttons=frozenset(),
        )
        if self._vibration_sink is not None:
            with contextlib.suppress(Exception):
                self._vibration_sink(0.0, 0.0)

    def close(self) -> None:
        self.neutral()
        with contextlib.suppress(Exception):
            self._pad.unregister_notification()
        self._vibration_sink = None
