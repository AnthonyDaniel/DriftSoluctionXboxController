"""Real measurements reported for the target Xbox One S 1708 controller.

Values are normalized to [-1, 1]. They are fixtures, not invented protocol
data: they come from the drift assessment supplied with the project brief.
"""

from __future__ import annotations

from controller_fix.calibration.analysis import Sample

# Left-stick resting samples, including the 53.5% worst case.
LEFT_REST_SAMPLES: tuple[Sample, ...] = (
    Sample(x=-0.01775, y=-0.36223),
    Sample(x=0.11501, y=0.05934),
    Sample(x=0.06400, y=-0.53100),
)

# Full physical displacement in the four cardinal directions and a diagonal.
FULL_DISPLACEMENT_POINTS: tuple[tuple[float, float], ...] = (
    (1.0, 0.0),
    (-1.0, 0.0),
    (0.0, 1.0),
    (0.0, -1.0),
    (0.7071067811865476, 0.7071067811865476),
)
