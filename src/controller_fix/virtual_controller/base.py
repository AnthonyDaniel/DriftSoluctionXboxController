"""Virtual controller contract used by the bridge."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class GamepadOutput:
    """One frame to send to the virtual controller (normalized values)."""

    left: tuple[float, float]
    right: tuple[float, float]
    left_trigger: float
    right_trigger: float
    buttons: frozenset[str]


class VirtualControllerError(RuntimeError):
    """Raised when the virtual controller backend cannot be used."""


class VirtualController(Protocol):
    def apply(self, output: GamepadOutput) -> None:
        """Send one frame to the virtual controller."""

    def neutral(self) -> None:
        """Return every axis, trigger and button to neutral immediately."""

    def close(self) -> None:
        """Release the virtual device."""
