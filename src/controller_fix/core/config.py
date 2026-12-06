"""Configuration models for stick filtering.

All axis values are normalized to ``[-1, 1]``. Deadzone thresholds are
fractions of the axis range in ``[0, MAX_DEADZONE]``.

Design note: "elliptical" and "asymmetric" deadzones are not separate modes.
``PER_AXIS`` with equal positive/negative thresholds per axis is elliptical;
with independent positive/negative thresholds it is asymmetric. Using one
well-tested filter avoids four near-duplicate implementations.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

MAX_DEADZONE = 0.95


class DeadzoneMode(StrEnum):
    """How a stick's raw position is filtered."""

    RADIAL = "radial"
    PER_AXIS = "per_axis"
    DIGITAL = "digital"


class ResponseCurve(StrEnum):
    """Output magnitude curve applied after the deadzone rescale."""

    LINEAR = "linear"
    EXPONENTIAL = "exponential"
    AGGRESSIVE = "aggressive"
    CUSTOM = "custom"


def _coerce_float(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _validate_deadzone(name: str, value: float) -> float:
    result = _coerce_float(name, value)
    if not 0.0 <= result <= MAX_DEADZONE:
        raise ValueError(f"{name} must be between 0 and {MAX_DEADZONE}, got {result}")
    return result


@dataclass(frozen=True, slots=True)
class AxisDeadzone:
    """Deadzone thresholds for one axis, split by direction."""

    positive: float = 0.0
    negative: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "positive", _validate_deadzone("positive", self.positive))
        object.__setattr__(self, "negative", _validate_deadzone("negative", self.negative))


@dataclass(frozen=True, slots=True)
class StickConfig:
    """Filter configuration for a single stick."""

    mode: DeadzoneMode = DeadzoneMode.RADIAL
    radius: float = 0.0
    x: AxisDeadzone = field(default_factory=AxisDeadzone)
    y: AxisDeadzone = field(default_factory=AxisDeadzone)
    hysteresis: float = 0.0
    curve: ResponseCurve = ResponseCurve.LINEAR
    exponent: float = 2.0
    digital_normalize_diagonal: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode", DeadzoneMode(self.mode))
        object.__setattr__(self, "curve", ResponseCurve(self.curve))
        object.__setattr__(self, "radius", _validate_deadzone("radius", self.radius))
        object.__setattr__(self, "hysteresis", _validate_deadzone("hysteresis", self.hysteresis))
        exponent = _coerce_float("exponent", self.exponent)
        if exponent <= 0.0:
            raise ValueError(f"exponent must be positive, got {exponent}")
        object.__setattr__(self, "exponent", exponent)
        for axis_name in ("x", "y"):
            if not isinstance(getattr(self, axis_name), AxisDeadzone):
                raise TypeError(f"{axis_name} must be an AxisDeadzone instance")


@dataclass(frozen=True, slots=True)
class ControllerConfig:
    """Filter configuration for both sticks of a controller."""

    left: StickConfig = field(default_factory=StickConfig)
    right: StickConfig = field(default_factory=StickConfig)

    def __post_init__(self) -> None:
        for stick_name in ("left", "right"):
            if not isinstance(getattr(self, stick_name), StickConfig):
                raise TypeError(f"{stick_name} must be a StickConfig instance")
