"""Stateful deadzone filters.

The filters are deterministic and allocation-light: the bridge runs them in a
polling loop, so no per-sample object creation is required.

Radial rescaling keeps the direction of the stick vector and maps the range
``[deadzone, 1]`` onto ``[0, 1]``, so full physical displacement still reaches
full output.

Hysteresis uses an activation threshold (the configured deadzone) and a release
threshold (``activation - hysteresis``). Once engaged, the filter keeps using
the release threshold until the stick falls below it, which prevents
oscillation around the deadzone boundary.
"""

from __future__ import annotations

import math

from controller_fix.core.config import (
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    ResponseCurve,
    StickConfig,
)

Point = tuple[float, float]

_INV_SQRT2 = 1.0 / math.sqrt(2.0)


def _clamp_unit(value: float) -> float:
    return max(-1.0, min(1.0, value))


def _apply_curve(magnitude: float, curve: ResponseCurve, exponent: float) -> float:
    if magnitude <= 0.0:
        return 0.0
    if curve is ResponseCurve.LINEAR:
        result = magnitude
    elif curve is ResponseCurve.EXPONENTIAL:
        result = magnitude**exponent
    elif curve is ResponseCurve.AGGRESSIVE:
        result = magnitude ** (1.0 / exponent)
    else:  # ResponseCurve.CUSTOM
        result = magnitude**exponent
    return min(1.0, max(0.0, result))


class StickFilter:
    """Applies one :class:`StickConfig` to a stream of stick positions."""

    def __init__(self, config: StickConfig) -> None:
        self._config = config
        self._radial_engaged = False
        self._axis_engaged: dict[str, bool] = {
            "x+": False,
            "x-": False,
            "y+": False,
            "y-": False,
        }

    @property
    def config(self) -> StickConfig:
        return self._config

    def reset(self) -> None:
        """Clear hysteresis state (call after reconnecting or switching profiles)."""
        self._radial_engaged = False
        self._axis_engaged = {"x+": False, "x-": False, "y+": False, "y-": False}

    def apply(self, x: float, y: float) -> Point:
        """Filter one raw position and return the corrected position."""
        x = _clamp_unit(x)
        y = _clamp_unit(y)
        if self._config.mode is DeadzoneMode.DIGITAL:
            return self._apply_digital(x, y)
        if self._config.mode is DeadzoneMode.PER_AXIS:
            return self._apply_per_axis(x, y)
        return self._apply_radial(x, y)

    def _apply_radial(self, x: float, y: float) -> Point:
        cfg = self._config
        magnitude = math.hypot(x, y)
        if magnitude == 0.0:
            self._radial_engaged = False
            return (0.0, 0.0)

        activation = cfg.radius
        release = max(0.0, activation - cfg.hysteresis)
        if self._radial_engaged:
            if magnitude <= release:
                self._radial_engaged = False
                threshold = activation
            else:
                threshold = release
        else:
            threshold = activation
            if magnitude > activation:
                self._radial_engaged = True

        if magnitude <= threshold:
            return (0.0, 0.0)
        scaled = min(1.0, (magnitude - threshold) / (1.0 - threshold))
        output_magnitude = _apply_curve(scaled, cfg.curve, cfg.exponent)
        return (
            x / magnitude * output_magnitude,
            y / magnitude * output_magnitude,
        )

    def _apply_per_axis(self, x: float, y: float) -> Point:
        cfg = self._config
        return (
            self._apply_axis(x, cfg.x, "x+", "x-"),
            self._apply_axis(y, cfg.y, "y+", "y-"),
        )

    def _apply_axis(
        self,
        value: float,
        thresholds: AxisDeadzone,
        positive_key: str,
        negative_key: str,
    ) -> float:
        threshold = self._resolve_threshold(value, thresholds, positive_key, negative_key)
        magnitude = abs(value)
        if magnitude <= threshold:
            return 0.0
        scaled = min(1.0, (magnitude - threshold) / (1.0 - threshold))
        cfg = self._config
        return math.copysign(_apply_curve(scaled, cfg.curve, cfg.exponent), value)

    def _resolve_threshold(
        self,
        value: float,
        thresholds: AxisDeadzone,
        positive_key: str,
        negative_key: str,
    ) -> float:
        is_positive = value >= 0.0
        activation = thresholds.positive if is_positive else thresholds.negative
        release = max(0.0, activation - self._config.hysteresis)
        key = positive_key if is_positive else negative_key
        magnitude = abs(value)

        if self._axis_engaged[key]:
            if magnitude <= release:
                self._axis_engaged[key] = False
                return activation
            return release

        if magnitude > activation:
            self._axis_engaged[key] = True
        return activation

    def _apply_digital(self, x: float, y: float) -> Point:
        cfg = self._config
        digital_x = self._digital_axis(x, cfg.x, "x+", "x-")
        digital_y = self._digital_axis(y, cfg.y, "y+", "y-")
        if cfg.digital_normalize_diagonal and digital_x != 0.0 and digital_y != 0.0:
            return (digital_x * _INV_SQRT2, digital_y * _INV_SQRT2)
        return (digital_x, digital_y)

    def _digital_axis(
        self,
        value: float,
        thresholds: AxisDeadzone,
        positive_key: str,
        negative_key: str,
    ) -> float:
        threshold = self._resolve_threshold(value, thresholds, positive_key, negative_key)
        if abs(value) <= threshold:
            return 0.0
        return 1.0 if value > 0.0 else -1.0


class FilterEngine:
    """Applies independent filters to the left and right sticks."""

    def __init__(self, config: ControllerConfig) -> None:
        self._config = config
        self.left = StickFilter(config.left)
        self.right = StickFilter(config.right)

    @property
    def config(self) -> ControllerConfig:
        return self._config

    def reset(self) -> None:
        self.left.reset()
        self.right.reset()

    def apply(self, left: Point, right: Point) -> tuple[Point, Point]:
        return (
            self.left.apply(*left),
            self.right.apply(*right),
        )
