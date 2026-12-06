"""Virtual Xbox 360 controller output."""

from controller_fix.virtual_controller.base import (
    GamepadOutput,
    VirtualController,
    VirtualControllerError,
)
from controller_fix.virtual_controller.vgamepad_backend import VgamepadController

__all__ = [
    "GamepadOutput",
    "VgamepadController",
    "VirtualController",
    "VirtualControllerError",
]
