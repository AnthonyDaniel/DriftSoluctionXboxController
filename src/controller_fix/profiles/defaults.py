"""Built-in filter profiles."""

from __future__ import annotations

from controller_fix.calibration.analysis import RestAnalysis
from controller_fix.core.config import (
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    ResponseCurve,
    StickConfig,
)

DEFAULT_PROFILES: dict[str, ControllerConfig] = {
    # 60% left / 5% right matches the requested defaults for the worn stick.
    "drift_repair": ControllerConfig(
        left=StickConfig(mode=DeadzoneMode.RADIAL, radius=0.60),
        right=StickConfig(mode=DeadzoneMode.RADIAL, radius=0.05),
    ),
    "casual_gaming": ControllerConfig(
        left=StickConfig(
            mode=DeadzoneMode.RADIAL,
            radius=0.10,
            curve=ResponseCurve.AGGRESSIVE,
            exponent=2.0,
        ),
        right=StickConfig(
            mode=DeadzoneMode.RADIAL,
            radius=0.05,
            curve=ResponseCurve.AGGRESSIVE,
            exponent=2.0,
        ),
    ),
    "keyboard_style": ControllerConfig(
        left=StickConfig(
            mode=DeadzoneMode.DIGITAL,
            x=AxisDeadzone(positive=0.40, negative=0.40),
            y=AxisDeadzone(positive=0.40, negative=0.40),
        ),
        right=StickConfig(mode=DeadzoneMode.RADIAL, radius=0.05),
    ),
    "original": ControllerConfig(),
}


def asymmetric_repair_from(
    analysis: RestAnalysis, *, right_radius: float = 0.05
) -> ControllerConfig:
    """Build a per-axis profile from measured resting positions.

    The profile only exists after calibration because its thresholds are data,
    not a fixed preset.
    """
    return ControllerConfig(
        left=StickConfig(
            mode=DeadzoneMode.PER_AXIS,
            x=analysis.recommended_x,
            y=analysis.recommended_y,
        ),
        right=StickConfig(mode=DeadzoneMode.RADIAL, radius=right_radius),
    )
