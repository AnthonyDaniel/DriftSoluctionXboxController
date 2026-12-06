from __future__ import annotations

import math

import pytest

from controller_fix.core.config import (
    MAX_DEADZONE,
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    StickConfig,
)


def test_axis_deadzone_coerces_integers_to_float() -> None:
    axis = AxisDeadzone(positive=0, negative=0.5)
    assert axis.positive == 0.0
    assert isinstance(axis.positive, float)


@pytest.mark.parametrize("value", [-0.01, MAX_DEADZONE + 0.01, math.nan, math.inf])
def test_axis_deadzone_rejects_invalid_values(value: float) -> None:
    with pytest.raises(ValueError):
        AxisDeadzone(positive=value)


def test_axis_deadzone_rejects_bool() -> None:
    with pytest.raises(TypeError):
        AxisDeadzone(positive=True)  # type: ignore[arg-type]


@pytest.mark.parametrize("mode", ["radial", "per_axis", "digital"])
def test_stick_config_accepts_string_modes(mode: str) -> None:
    config = StickConfig(mode=mode)  # type: ignore[arg-type]
    assert config.mode is DeadzoneMode(mode)


def test_stick_config_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError):
        StickConfig(mode="bogus")  # type: ignore[arg-type]


@pytest.mark.parametrize("exponent", [0.0, -1.0, math.nan])
def test_stick_config_rejects_invalid_exponent(exponent: float) -> None:
    with pytest.raises(ValueError):
        StickConfig(exponent=exponent)


def test_stick_config_rejects_plain_axis_configuration() -> None:
    with pytest.raises(TypeError):
        StickConfig(x={"positive": 0.1})  # type: ignore[arg-type]


def test_controller_config_rejects_plain_stick_configuration() -> None:
    with pytest.raises(TypeError):
        ControllerConfig(left={"mode": "radial"})  # type: ignore[arg-type]


def test_controller_config_defaults_to_no_correction() -> None:
    config = ControllerConfig()
    assert config.left.radius == 0.0
    assert config.right.radius == 0.0
