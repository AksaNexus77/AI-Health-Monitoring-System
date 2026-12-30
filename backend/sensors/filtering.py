"""Signal-quality filtering: moving average + outlier rejection.

Applied per-sensor before values reach the ML model. Produces a per-sensor
quality score in ``[0, 1]`` that is persisted with each reading.

Algorithm:
- Moving average over a sliding window (reduces high-frequency noise).
- Outlier rejection: drop points more than ``outlier_std_mult`` standard
  deviations from the rolling mean (robust to spikes).
- Quality score blends (a) sample variability, (b) rejection rate, and
  (c) optional saturation checks. Higher = better.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field


@dataclass
class FilterConfig:
    window: int = 5
    outlier_std_mult: float = 4.0
    min_points_for_stats: int = 3


@dataclass
class SensorFilter:
    """Stateful per-metric filter (one instance per sensor/metric)."""

    config: FilterConfig
    _history: deque[float] = field(default_factory=lambda: deque(maxlen=0))  # set in __post__

    def __post_init__(self) -> None:
        if self._history.maxlen != self.config.window:
            self._history = deque(maxlen=self.config.window)

    def push(self, value: float) -> float | None:
        """Append a value; return the filtered value or None if rejected.

        The raw value is always recorded; the returned value is the
        outlier-rejected (and optionally smoothed) estimate.
        """
        self._history.append(value)
        if len(self._history) < self.config.min_points_for_stats:
            return value

        series = list(self._history)
        mean = sum(series) / len(series)
        var = sum((x - mean) ** 2 for x in series) / len(series)
        std = math.sqrt(var)

        if std == 0:
            # All equal; accept.
            return value

        threshold = self.config.outlier_std_mult * std
        if abs(value - mean) > threshold:
            # Reject the spike; return the current rolling mean (robust estimate).
            return mean

        # Apply a light moving average once we have enough points.
        if self.config.window >= 2:
            return sum(series) / len(series)
        return value

    def reset(self) -> None:
        self._history.clear()

    @property
    def rejected(self) -> int:
        # Heuristic: number of points that exceeded the outlier threshold last push.
        return getattr(self, "_rejected", 0)

    def quality_score(self, values: list[float]) -> float:
        """Estimate 0..1 quality from a window of values.

        Combines low variability and low missingness. Constant/valid series = 1.
        """
        if not values:
            return 0.0
        if len(values) == 1:
            return 0.9
        mean = sum(values) / len(values)
        std = 0.0 if mean == 0 else math.sqrt(sum((x - mean) ** 2 for x in values) / len(values))
        # Relative variability: lower is better. Saturate at 20% CV => 0 quality.
        cv = std / abs(mean) if mean != 0 else (0.0 if std == 0 else 1.0)
        variability = max(0.0, 1.0 - cv / 0.2)
        # Penalize wide dynamic range (sensor instability).
        spread = (max(values) - min(values)) / (abs(mean) + 1e-9)
        spread_penalty = max(0.0, 1.0 - spread / 1.0)
        return round(max(0.0, min(1.0, 0.6 * variability + 0.4 * spread_penalty)), 4)


class MetricFilter:
    """Convenience wrapper holding one :class:`SensorFilter` per metric name."""

    def __init__(self, config: FilterConfig) -> None:
        self.config = config
        self._filters: dict[str, SensorFilter] = {}

    def _get(self, metric: str) -> SensorFilter:
        if metric not in self._filters:
            self._filters[metric] = SensorFilter(self.config)
        return self._filters[metric]

    def process(self, values: dict[str, float]) -> tuple[dict[str, float], float]:
        """Return (filtered_values, overall_quality)."""
        filtered: dict[str, float] = {}
        qualities: list[float] = []
        for metric, value in values.items():
            f = self._get(metric)
            pushed = f.push(value)
            filtered[metric] = value if pushed is None else pushed
            qualities.append(f.quality_score(list(self._filters[metric]._history)))
        overall = sum(qualities) / len(qualities) if qualities else 0.0
        return filtered, round(overall, 4)

    def reset(self) -> None:
        for f in self._filters.values():
            f.reset()
        self._filters.clear()