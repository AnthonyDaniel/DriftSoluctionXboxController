from __future__ import annotations

import math

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from controller_fix.calibration.analysis import Sample
from controller_fix.core.config import (
    MAX_DEADZONE,
    AxisDeadzone,
    ControllerConfig,
    DeadzoneMode,
    ResponseCurve,
    StickConfig,
)
from controller_fix.filters.engine import FilterEngine, StickFilter, _apply_curve
from tests.fixtures.measurements import FULL_DISPLACEMENT_POINTS, LEFT_REST_SAMPLES


def magnitude(point: tuple[float, float]) -> float:
    return math.hypot(*point)


@pytest.mark.parametrize(
    "sample",
    LEFT_REST_SAMPLES,
    ids=[f"rest-{index}" for index in range(len(LEFT_REST_SAMPLES))],
)
def test_required_left_samples_are_zero_with_60_percent_radial(sample: Sample) -> None:
    stick = StickFilter(StickConfig(mode=DeadzoneMode.RADIAL, radius=0.60))
    output = stick.apply(sample.x, sample.y)
    assert output == (0.0, 0.0)


@pytest.mark.parametrize("point", FULL_DISPLACEMENT_POINTS)
def test_full_displacement_still_reaches_full_output(point: tuple[float, float]) -> None:
    stick = StickFilter(StickConfig(radius=0.60))
    output = stick.apply(*point)
    assert magnitude(output) == pytest.approx(1.0, abs=1e-9)


def test_radial_rescale_maps_midpoint_to_half() -> None:
    stick = StickFilter(StickConfig(radius=0.20))
    assert stick.apply(0.60, 0.0) == pytest.approx((0.50, 0.0))


def test_radial_filter_preserves_direction() -> None:
    stick = StickFilter(StickConfig(radius=0.20))
    output = stick.apply(0.30, 0.40)
    assert output[0] / output[1] == pytest.approx(0.30 / 0.40)


def test_per_axis_thresholds_are_independent() -> None:
    config = StickConfig(
        mode=DeadzoneMode.PER_AXIS,
        x=AxisDeadzone(positive=0.20, negative=0.20),
        y=AxisDeadzone(positive=0.50, negative=0.50),
    )
    stick = StickFilter(config)
    x_out, y_out = stick.apply(0.60, 0.40)
    assert x_out == pytest.approx(0.50)
    assert y_out == 0.0


def test_per_axis_supports_asymmetric_thresholds() -> None:
    config = StickConfig(
        mode=DeadzoneMode.PER_AXIS,
        x=AxisDeadzone(positive=0.50, negative=0.10),
        y=AxisDeadzone(positive=0.0, negative=0.0),
    )
    stick = StickFilter(config)
    assert stick.apply(0.60, 0.0)[0] == pytest.approx(0.20)
    assert stick.apply(-0.50, 0.0)[0] == pytest.approx(-(0.50 - 0.10) / 0.90)


def test_digital_mode_snaps_to_full_deflection() -> None:
    config = StickConfig(
        mode=DeadzoneMode.DIGITAL,
        x=AxisDeadzone(positive=0.40, negative=0.40),
        y=AxisDeadzone(positive=0.40, negative=0.40),
    )
    stick = StickFilter(config)
    assert stick.apply(0.90, 0.0) == (1.0, 0.0)
    assert stick.apply(-0.90, 0.0) == (-1.0, 0.0)
    assert stick.apply(0.30, 0.0) == (0.0, 0.0)


def test_digital_diagonal_is_normalized() -> None:
    config = StickConfig(
        mode=DeadzoneMode.DIGITAL,
        x=AxisDeadzone(positive=0.40, negative=0.40),
        y=AxisDeadzone(positive=0.40, negative=0.40),
    )
    output = StickFilter(config).apply(0.90, 0.90)
    assert output == pytest.approx((1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0)))


def test_digital_diagonal_normalization_can_be_disabled() -> None:
    config = StickConfig(
        mode=DeadzoneMode.DIGITAL,
        x=AxisDeadzone(positive=0.40, negative=0.40),
        y=AxisDeadzone(positive=0.40, negative=0.40),
        digital_normalize_diagonal=False,
    )
    assert StickFilter(config).apply(0.90, 0.90) == (1.0, 1.0)


def test_radial_hysteresis_holds_until_release_threshold() -> None:
    stick = StickFilter(StickConfig(radius=0.60, hysteresis=0.10))

    assert stick.apply(0.55, 0.0) == (0.0, 0.0)
    stick.apply(0.70, 0.0)  # engage
    assert stick.apply(0.55, 0.0)[0] == pytest.approx(0.10)
    assert stick.apply(0.45, 0.0) == (0.0, 0.0)
    assert stick.apply(0.55, 0.0) == (0.0, 0.0)


def test_digital_hysteresis_holds_until_release_threshold() -> None:
    config = StickConfig(
        mode=DeadzoneMode.DIGITAL,
        x=AxisDeadzone(positive=0.50, negative=0.50),
        y=AxisDeadzone(positive=0.50, negative=0.50),
        hysteresis=0.20,
    )
    stick = StickFilter(config)

    assert stick.apply(0.40, 0.0) == (0.0, 0.0)
    assert stick.apply(0.60, 0.0) == (1.0, 0.0)
    assert stick.apply(0.40, 0.0) == (1.0, 0.0)
    assert stick.apply(0.20, 0.0) == (0.0, 0.0)
    assert stick.apply(0.40, 0.0) == (0.0, 0.0)


def test_response_curves_change_post_deadzone_response() -> None:
    base = {"radius": 0.20}
    linear = StickFilter(StickConfig(**base, curve=ResponseCurve.LINEAR))
    exponential = StickFilter(
        StickConfig(**base, curve=ResponseCurve.EXPONENTIAL, exponent=2.0)
    )
    aggressive = StickFilter(
        StickConfig(**base, curve=ResponseCurve.AGGRESSIVE, exponent=2.0)
    )
    custom = StickFilter(StickConfig(**base, curve=ResponseCurve.CUSTOM, exponent=3.0))

    assert linear.apply(0.60, 0.0)[0] == pytest.approx(0.50)
    assert exponential.apply(0.60, 0.0)[0] == pytest.approx(0.25)
    assert aggressive.apply(0.60, 0.0)[0] == pytest.approx(math.sqrt(0.50))
    assert custom.apply(0.60, 0.0)[0] == pytest.approx(0.125)


def test_sticks_are_filtered_independently() -> None:
    engine = FilterEngine(
        ControllerConfig(
            left=StickConfig(radius=0.60),
            right=StickConfig(radius=0.05),
        )
    )
    left, right = engine.apply((-0.01775, -0.36223), (0.50, 0.0))
    assert left == (0.0, 0.0)
    assert right[0] == pytest.approx((0.50 - 0.05) / 0.95)


def test_reset_clears_hysteresis_state() -> None:
    stick = StickFilter(StickConfig(radius=0.60, hysteresis=0.10))
    stick.apply(0.70, 0.0)
    stick.reset()
    assert stick.apply(0.55, 0.0) == (0.0, 0.0)


def test_filter_exposes_its_configuration() -> None:
    config = StickConfig(radius=0.25)
    assert StickFilter(config).config is config


def test_engine_reset_clears_both_sticks() -> None:
    engine = FilterEngine(
        ControllerConfig(
            left=StickConfig(radius=0.60, hysteresis=0.10),
            right=StickConfig(radius=0.60, hysteresis=0.10),
        )
    )
    engine.apply((0.70, 0.0), (0.70, 0.0))
    engine.reset()
    left, right = engine.apply((0.55, 0.0), (0.55, 0.0))
    assert left == (0.0, 0.0)
    assert right == (0.0, 0.0)


def test_curve_of_zero_magnitude_is_zero() -> None:
    assert _apply_curve(0.0, ResponseCurve.EXPONENTIAL, 2.0) == 0.0


def test_input_values_are_clamped_to_unit_range() -> None:
    output = StickFilter(StickConfig(radius=0.0)).apply(2.0, -2.0)
    assert magnitude(output) == pytest.approx(1.0)
    assert output == pytest.approx((1.0 / math.sqrt(2.0), -1.0 / math.sqrt(2.0)))


@given(
    x=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
    y=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
    radius=st.floats(min_value=0.0, max_value=MAX_DEADZONE),
)
@settings(max_examples=200)
def test_radial_output_is_bounded(x: float, y: float, radius: float) -> None:
    output = StickFilter(StickConfig(radius=radius)).apply(x, y)
    assert magnitude(output) <= 1.0 + 1e-9


@given(
    x=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
    y=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
)
@settings(max_examples=200)
def test_positions_inside_the_deadzone_produce_zero(x: float, y: float) -> None:
    radius = math.hypot(x, y)
    assume(radius <= MAX_DEADZONE)
    output = StickFilter(StickConfig(radius=radius)).apply(x, y)
    assert output == (0.0, 0.0)


@given(
    angle=st.floats(min_value=-math.pi, max_value=math.pi, allow_nan=False),
    radius=st.floats(min_value=0.0, max_value=MAX_DEADZONE),
)
@settings(max_examples=200)
def test_full_displacement_reaches_full_output_for_any_angle(angle: float, radius: float) -> None:
    output = StickFilter(StickConfig(radius=radius)).apply(math.cos(angle), math.sin(angle))
    assert magnitude(output) == pytest.approx(1.0, abs=1e-9)


@given(
    x=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
    y=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
    radius=st.floats(min_value=0.0, max_value=MAX_DEADZONE),
)
@settings(max_examples=200)
def test_property_radial_filter_preserves_direction(
    x: float, y: float, radius: float
) -> None:
    output = StickFilter(StickConfig(radius=radius)).apply(x, y)
    if magnitude(output) == 0.0:
        return
    cross = x * output[1] - y * output[0]
    dot = x * output[0] + y * output[1]
    assert cross == pytest.approx(0.0, abs=1e-9)
    assert dot >= 0.0


def test_radial_output_is_monotonic_with_displacement() -> None:
    stick = StickFilter(StickConfig(radius=0.30))
    previous = -1.0
    for step in range(101):
        distance = step / 100.0
        output = stick.apply(distance * 0.6, distance * 0.8)
        current = magnitude(output)
        assert current >= previous - 1e-12
        previous = current
