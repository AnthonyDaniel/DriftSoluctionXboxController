from __future__ import annotations

import math

import pytest

from controller_fix.calibration.analysis import (
    Sample,
    _outlier_mask,
    _percentile,
    analyze_directional,
    analyze_rest,
    circularity,
)
from tests.fixtures.measurements import LEFT_REST_SAMPLES


def test_rest_analysis_of_a_static_cluster() -> None:
    samples = [Sample(x=0.02, y=0.01) for _ in range(100)]
    analysis = analyze_rest(samples)

    expected_distance = math.hypot(0.02, 0.01)
    assert analysis.sample_count == 100
    assert analysis.center_x == pytest.approx(0.02)
    assert analysis.center_y == pytest.approx(0.01)
    assert analysis.jitter_rms == pytest.approx(0.0)
    assert analysis.stability_score == pytest.approx(1.0)
    assert analysis.drift_max == pytest.approx(expected_distance)
    assert analysis.recommended_radius == pytest.approx(expected_distance * 1.1)


def test_recommendation_covers_the_requested_percentile_with_margin() -> None:
    samples = [Sample(0.20, 0.0), Sample(-0.30, 0.10), Sample(0.0, 0.15)]
    analysis = analyze_rest(samples, percentile_rank=100.0, margin=0.10)

    expected = max(sample.magnitude for sample in samples) * 1.10
    assert analysis.recommended_radius == pytest.approx(expected)


def test_recommendation_is_split_by_axis_direction() -> None:
    samples = [Sample(0.20, 0.0)] * 10 + [Sample(-0.40, 0.0)] * 10
    analysis = analyze_rest(samples)

    assert analysis.recommended_x.positive == pytest.approx(0.20 * 1.10)
    assert analysis.recommended_x.negative == pytest.approx(0.40 * 1.10)
    assert analysis.recommended_y.positive == 0.0
    assert analysis.recommended_y.negative == 0.0


def test_outliers_are_excluded_from_the_recommendation() -> None:
    samples = [Sample(0.10, 0.0) for _ in range(99)] + [Sample(0.90, 0.0)]
    analysis = analyze_rest(samples)

    assert analysis.outlier_count == 1
    assert analysis.drift_max == pytest.approx(0.90)
    assert analysis.recommended_radius < 0.20


def test_jitter_and_stability_reflect_a_moving_rest_position() -> None:
    samples = [Sample(0.01, 0.0), Sample(-0.01, 0.0)] * 50
    analysis = analyze_rest(samples)

    assert analysis.center_x == pytest.approx(0.0)
    assert analysis.jitter_rms == pytest.approx(0.01)
    assert analysis.stability_score == pytest.approx(0.90)


def test_required_left_samples_recommend_a_deadzone_covering_them() -> None:
    analysis = analyze_rest(LEFT_REST_SAMPLES)
    worst_case = max(sample.magnitude for sample in LEFT_REST_SAMPLES)

    assert analysis.recommended_radius >= worst_case
    assert analysis.recommended_radius <= 0.95


def test_sample_rejects_non_finite_coordinates() -> None:
    with pytest.raises(ValueError):
        Sample(math.nan, 0.0)
    with pytest.raises(ValueError):
        Sample(0.0, math.inf)


def test_percentile_rejects_empty_and_invalid_rank() -> None:
    with pytest.raises(ValueError):
        _percentile([], 50.0)
    with pytest.raises(ValueError):
        _percentile([1.0], 101.0)


def test_outlier_mask_needs_three_samples() -> None:
    assert _outlier_mask([0.1, 0.9], 3.0) == [False, False]


def test_empty_samples_are_rejected() -> None:
    with pytest.raises(ValueError):
        analyze_rest([])


def test_analyze_rest_rejects_invalid_options() -> None:
    with pytest.raises(ValueError):
        analyze_rest([Sample(0.1, 0.0)], margin=-0.1)
    with pytest.raises(ValueError):
        analyze_rest([Sample(0.1, 0.0)], outlier_threshold=0.0)


@pytest.mark.parametrize("rank", [0.0, 101.0])
def test_invalid_percentile_is_rejected(rank: float) -> None:
    with pytest.raises(ValueError):
        analyze_rest([Sample(0.1, 0.0)], percentile_rank=rank)


def test_directional_analysis_reports_hysteresis_gap() -> None:
    by_direction = {
        "left": [Sample(-0.30, 0.0) for _ in range(10)],
        "right": [Sample(0.10, 0.0) for _ in range(10)],
        "up": [Sample(0.0, 0.20) for _ in range(10)],
    }
    analysis = analyze_directional(by_direction)

    assert analysis.centers["left"] == pytest.approx((-0.30, 0.0))
    assert analysis.hysteresis_gap == pytest.approx(0.40)
    assert analysis.max_center_shift >= 0.40


def test_directional_analysis_requires_enough_samples() -> None:
    with pytest.raises(ValueError):
        analyze_directional({"left": [Sample(0.0, 0.0)]}, min_samples=2)
    with pytest.raises(ValueError):
        analyze_directional({"left": [Sample(0.0, 0.0)]}, min_samples=0)


def test_circularity_of_a_circle_is_one() -> None:
    samples = [
        Sample(0.8 * math.cos(index * math.tau / 360), 0.8 * math.sin(index * math.tau / 360))
        for index in range(360)
    ]
    assert circularity(samples) == pytest.approx(1.0)


def test_circularity_of_an_ellipse_is_lower_than_a_circle() -> None:
    ellipse = [
        Sample(
            x=0.9 * math.cos(index * math.tau / 360),
            y=0.4 * math.sin(index * math.tau / 360),
        )
        for index in range(360)
    ]
    value = circularity(ellipse)
    assert 0.5 < value < 0.9


def test_circularity_without_enough_directions_is_one() -> None:
    assert circularity([Sample(0.0, 0.0)]) == 1.0


def test_circularity_rejects_too_few_sectors() -> None:
    with pytest.raises(ValueError):
        circularity([Sample(0.5, 0.0)], sectors=1)
