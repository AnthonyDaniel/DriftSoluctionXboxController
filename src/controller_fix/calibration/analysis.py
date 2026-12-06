"""Statistical analysis of stick resting positions.

A single center sample is not enough on a worn stick: the resting position
moves after the stick is released. The functions here work on a distribution
of samples and recommend a deadzone that covers the observed positions with a
configurable safety margin.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from controller_fix.core.config import MAX_DEADZONE, AxisDeadzone

_OPPOSITE_DIRECTION = {
    "left": "right",
    "right": "left",
    "up": "down",
    "down": "up",
}


@dataclass(frozen=True, slots=True)
class Sample:
    """One normalized stick reading."""

    x: float
    y: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.x) and math.isfinite(self.y)):
            raise ValueError("sample coordinates must be finite")

    @property
    def magnitude(self) -> float:
        return math.hypot(self.x, self.y)

    @property
    def angle(self) -> float:
        return math.atan2(self.y, self.x)


@dataclass(frozen=True, slots=True)
class RestAnalysis:
    """Result of analyzing a distribution of resting positions."""

    sample_count: int
    center_x: float
    center_y: float
    drift_p50: float
    drift_p95: float
    drift_max: float
    jitter_rms: float
    stability_score: float
    outlier_count: int
    recommended_radius: float
    recommended_x: AxisDeadzone
    recommended_y: AxisDeadzone


@dataclass(frozen=True, slots=True)
class DirectionalAnalysis:
    """Resting-position centers grouped by the direction the stick came from."""

    centers: dict[str, tuple[float, float]]
    max_center_shift: float
    hysteresis_gap: float


def _percentile(values: Sequence[float], rank: float) -> float:
    if not values:
        raise ValueError("at least one value is required")
    if not 0.0 <= rank <= 100.0:
        raise ValueError(f"percentile rank must be in [0, 100], got {rank}")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * (rank / 100.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _outlier_mask(distances: Sequence[float], threshold: float) -> list[bool]:
    if len(distances) < 3:
        return [False] * len(distances)
    median = statistics.median(distances)
    mad = statistics.median(abs(value - median) for value in distances)
    if mad > 0.0:
        spread = 1.4826 * mad
    else:
        spread = statistics.pstdev(distances)
        if spread == 0.0:
            return [False] * len(distances)
    limit = median + threshold * spread
    return [value > limit for value in distances]


def _directional_recommendation(
    values: Sequence[float],
    *,
    positive: bool,
    percentile_rank: float,
    margin: float,
) -> float:
    magnitudes = [abs(value) for value in values if (value > 0.0) == positive]
    if not magnitudes:
        return 0.0
    return min(MAX_DEADZONE, _percentile(magnitudes, percentile_rank) * (1.0 + margin))


def analyze_rest(
    samples: Sequence[Sample],
    *,
    percentile_rank: float = 99.0,
    margin: float = 0.10,
    outlier_threshold: float = 3.0,
) -> RestAnalysis:
    """Analyze resting samples and recommend radial and per-axis deadzones.

    ``percentile_rank`` is the share of resting positions the recommendation
    must cover; ``margin`` is a fractional safety margin on top of it.
    Outliers are excluded from the recommendation but remain in the reported
    maximum drift.
    """
    if not samples:
        raise ValueError("at least one sample is required")
    if not 0.0 < percentile_rank <= 100.0:
        raise ValueError(f"percentile_rank must be in (0, 100], got {percentile_rank}")
    if margin < 0.0:
        raise ValueError(f"margin must be non-negative, got {margin}")
    if outlier_threshold <= 0.0:
        raise ValueError(f"outlier_threshold must be positive, got {outlier_threshold}")

    xs = [sample.x for sample in samples]
    ys = [sample.y for sample in samples]
    center_x = float(statistics.median(xs))
    center_y = float(statistics.median(ys))

    distances = [sample.magnitude for sample in samples]
    mask = _outlier_mask(distances, outlier_threshold)
    inliers = [sample for sample, flagged in zip(samples, mask, strict=True) if not flagged]
    inlier_distances = [sample.magnitude for sample in inliers]
    squared_offsets = (
        (sample.x - center_x) ** 2 + (sample.y - center_y) ** 2 for sample in inliers
    )
    jitter_rms = math.sqrt(statistics.fmean(squared_offsets))
    stability_score = max(0.0, 1.0 - jitter_rms / 0.10)

    recommended_radius = min(
        MAX_DEADZONE,
        _percentile(inlier_distances, percentile_rank) * (1.0 + margin),
    )
    inlier_xs = [sample.x for sample in inliers]
    inlier_ys = [sample.y for sample in inliers]
    recommended_x = AxisDeadzone(
        positive=_directional_recommendation(
            inlier_xs,
            positive=True,
            percentile_rank=percentile_rank,
            margin=margin,
        ),
        negative=_directional_recommendation(
            inlier_xs,
            positive=False,
            percentile_rank=percentile_rank,
            margin=margin,
        ),
    )
    recommended_y = AxisDeadzone(
        positive=_directional_recommendation(
            inlier_ys,
            positive=True,
            percentile_rank=percentile_rank,
            margin=margin,
        ),
        negative=_directional_recommendation(
            inlier_ys,
            positive=False,
            percentile_rank=percentile_rank,
            margin=margin,
        ),
    )

    return RestAnalysis(
        sample_count=len(samples),
        center_x=center_x,
        center_y=center_y,
        drift_p50=_percentile(distances, 50.0),
        drift_p95=_percentile(distances, 95.0),
        drift_max=max(distances),
        jitter_rms=jitter_rms,
        stability_score=stability_score,
        outlier_count=sum(mask),
        recommended_radius=recommended_radius,
        recommended_x=recommended_x,
        recommended_y=recommended_y,
    )


def analyze_directional(
    samples_by_direction: Mapping[str, Sequence[Sample]],
    *,
    min_samples: int = 1,
) -> DirectionalAnalysis:
    """Compare resting centers reached from different movement directions.

    A large shift between opposing directions means mechanical hysteresis:
    the stick does not return to the same place depending on how it was
    released. That shift is part of what the deadzone has to cover.
    """
    if min_samples < 1:
        raise ValueError(f"min_samples must be at least 1, got {min_samples}")

    centers: dict[str, tuple[float, float]] = {}
    for direction, samples in samples_by_direction.items():
        if len(samples) < min_samples:
            continue
        centers[direction] = (
            float(statistics.median(sample.x for sample in samples)),
            float(statistics.median(sample.y for sample in samples)),
        )
    if not centers:
        raise ValueError("no direction has enough samples")

    names = list(centers)
    max_center_shift = 0.0
    for index, first in enumerate(names):
        for second in names[index + 1 :]:
            max_center_shift = max(
                max_center_shift,
                math.dist(centers[first], centers[second]),
            )

    hysteresis_gap = 0.0
    for direction, opposite in _OPPOSITE_DIRECTION.items():
        if direction in centers and opposite in centers:
            hysteresis_gap = max(
                hysteresis_gap,
                math.dist(centers[direction], centers[opposite]),
            )

    return DirectionalAnalysis(
        centers=centers,
        max_center_shift=max_center_shift,
        hysteresis_gap=hysteresis_gap,
    )


def circularity(samples: Sequence[Sample], *, sectors: int = 8, min_radius: float = 0.05) -> float:
    """Ratio between the smallest and largest sector radius of a range sweep.

    ``1.0`` means perfectly circular; lower values indicate an axis that
    cannot reach the same distance as the others. Samples inside
    ``min_radius`` are ignored because they carry no direction information.
    """
    if sectors < 2:
        raise ValueError(f"sectors must be at least 2, got {sectors}")
    buckets: list[list[float]] = [[] for _ in range(sectors)]
    for sample in samples:
        magnitude = sample.magnitude
        if magnitude < min_radius:
            continue
        index = int(((sample.angle + math.pi) / (2.0 * math.pi)) * sectors) % sectors
        buckets[index].append(magnitude)
    sector_radii = [max(bucket) for bucket in buckets if bucket]
    if len(sector_radii) < 2:
        return 1.0
    return min(sector_radii) / max(sector_radii)
