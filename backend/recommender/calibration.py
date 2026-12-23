"""
Calibration of recommendation strength against real outcomes.

Strength (0-100) is an uncalibrated score. Given past recommendations with
their stored strength and whether the game was then played, this fits a
monotonic curve (isotonic regression, pool-adjacent-violators) so a strength
value can be read as "the observed share of such recommendations that were
played". Pure Python: no new dependency, no database access.
See specs/enhanced-recommendations.md Phase 5.
"""

import json
from bisect import bisect_left
from dataclasses import dataclass, field

DEFAULT_MIN_SAMPLES = 30


@dataclass
class CalibrationCurve:
    """Piecewise-linear map from strength to observed rate; points sorted by strength."""

    points: list[tuple[float, float]] = field(default_factory=list)

    def predict(self, strength: float) -> float:
        xs = [p[0] for p in self.points]
        if strength <= xs[0]:
            return self.points[0][1]
        if strength >= xs[-1]:
            return self.points[-1][1]
        i = bisect_left(xs, strength)
        (x0, y0), (x1, y1) = self.points[i - 1], self.points[i]
        return y0 + (y1 - y0) * (strength - x0) / (x1 - x0)

    def to_json(self) -> str:
        return json.dumps(self.points)

    @classmethod
    def from_json(cls, raw: str) -> "CalibrationCurve":
        return cls(points=[(float(x), float(y)) for x, y in json.loads(raw)])


def fit_calibration(samples: list[tuple[float, bool]], min_samples: int = DEFAULT_MIN_SAMPLES):
    """Fit a non-decreasing curve from (strength, outcome) pairs, or None if too few samples."""
    if len(samples) < min_samples:
        return None

    # Pool-adjacent-violators over blocks of [sum_of_outcomes, count, x_min, x_max].
    blocks: list[list[float]] = []
    for strength, outcome in sorted(samples, key=lambda s: s[0]):
        if blocks and blocks[-1][3] == strength:
            blocks[-1][0] += 1.0 if outcome else 0.0
            blocks[-1][1] += 1
        else:
            blocks.append([1.0 if outcome else 0.0, 1, strength, strength])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            last = blocks.pop()
            blocks[-1][0] += last[0]
            blocks[-1][1] += last[1]
            blocks[-1][3] = last[3]

    points: list[tuple[float, float]] = []
    for total, count, x_min, x_max in blocks:
        rate = total / count
        points.append((float(x_min), rate))
        if x_max != x_min:
            points.append((float(x_max), rate))
    return CalibrationCurve(points=points)


def expected_calibration_error(samples: list[tuple[float, bool]], bins: int = 10) -> float:
    """
    Weighted average gap between predicted probability (0-1) and observed rate,
    over equal-width bins. 0 means perfectly calibrated.
    """
    if not samples:
        return 0.0
    buckets: dict[int, list[tuple[float, bool]]] = {}
    for probability, outcome in samples:
        index = min(int(probability * bins), bins - 1)
        buckets.setdefault(index, []).append((probability, outcome))
    error = 0.0
    for items in buckets.values():
        predicted = sum(p for p, _ in items) / len(items)
        observed = sum(1 for _, o in items if o) / len(items)
        error += len(items) / len(samples) * abs(predicted - observed)
    return error
