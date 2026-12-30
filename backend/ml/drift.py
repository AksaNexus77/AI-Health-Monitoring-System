"""Feature-drift detection.

Uses a population-stability-index (PSI) against a training baseline when
available, and falls back to a simple standardized-deviation check. PSI > 0.2
is conventionally "moderate drift", > 0.5 "significant drift".

The baseline is stored per model version (``ModelVersion.drift_baseline``) as a
mapping feature -> {mean, std}.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from typing import Any

from .features import FEATURE_FIELDS

logger = logging.getLogger("AI-HMS.ml.drift")

PSI_MODERATE = 0.2
PSI_SEVERE = 0.5


def psi(expected: Sequence[float], actual: Sequence[float], bins: int = 10) -> float:
    """Population Stability Index between two distributions."""
    if len(expected) < 2 or len(actual) < 2:
        return 0.0
    exp = list(expected)
    act = list(actual)
    # Use bin edges from the expected distribution.
    ordered = sorted(exp)
    edges = [ordered[int(i * (len(ordered) - 1) / bins)] for i in range(bins + 1)]
    edges = sorted(set(edges))

    def _dist(series: list[float]) -> list[float]:
        counts = [0] * len(edges)
        for v in series:
            idx = 0
            for i in range(len(edges) - 1):
                if edges[i] <= v < edges[i + 1] or (i == len(edges) - 2 and v >= edges[i]):
                    idx = i
                    break
            counts[idx] += 1
        total = len(series) or 1
        return [c / total for c in counts]

    exp_p = _dist(exp)
    act_p = _dist(act)
    # Smooth zeros to avoid infinities.
    eps = 1e-6
    exp_p = [max(p, eps) for p in exp_p]
    act_p = [max(p, eps) for p in act_p]
    return float(sum((a - e) * math.log(a / e) for e, a in zip(exp_p, act_p, strict=True)))


def check_drift(
    features: Sequence[float],
    baseline: dict[str, Any] | None,
    *,
    features_names: Sequence[str] = FEATURE_FIELDS,
) -> dict[str, Any]:
    """Compare a single observation's window/features to the training baseline.

    When a full baseline window is not available for a single sample, we fall
    back to a z-score style deviation using baseline mean/std per feature.
    Returns a report with ``drifted`` flag and per-feature details.
    """
    if not baseline:
        return {"drifted": False, "reason": "no_baseline", "features": []}

    baseline_mean = baseline.get("mean") or {}
    baseline_std = baseline.get("std") or {}
    details: list[dict[str, Any]] = []
    drifted = False

    for i, name in enumerate(features_names):
        if i >= len(features):
            continue
        val = float(features[i])
        mean = float(baseline_mean.get(name, val))
        std = float(baseline_std.get(name, 0.0) or 0.0)
        z = (0.0 if val == mean else float("inf")) if std == 0 else abs(val - mean) / std
        # z > 3 is a strong single-sample signal; PSI needs a window.
        if z > 3:
            drifted = True
        details.append({"feature": name, "value": val, "z": round(z, 4), "drifted": z > 3})

    return {
        "drifted": drifted,
        "method": "zscore",
        "features": details,
        "threshold": 3.0,
    }


def check_drift_psi(
    window: Sequence[float],
    baseline: dict[str, Any] | None,
    *,
    feature: str,
) -> float:
    """PSI for a single feature's window against a baseline window (stored list)."""
    if not baseline:
        return 0.0
    baseline_window = baseline.get("window") or {}
    series = baseline_window.get(feature)
    if not series:
        return 0.0
    return psi(series, list(window))


__all__ = ["check_drift", "check_drift_psi", "psi", "PSI_MODERATE", "PSI_SEVERE"]