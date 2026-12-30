"""SHAP-style explanations.

Produces top-3 feature contributions for a prediction. If a trained tree model
and the ``shap`` package are available, a real ``TreeExplainer`` is used;
otherwise a deterministic fallback (deviation-from-baseline) is returned so the
API contract is stable.

Trade-off note: SHAP is optional; the fallback guarantees /api/v1/vitals and
vitals_update always carry an ``explanations`` list of length <= 3.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import numpy as np

from .features import FEATURE_FIELDS

logger = logging.getLogger("AI-HMS.ml.explain")

try:  # pragma: no cover - optional
    import shap

    SHAP_AVAILABLE = True
except Exception:  # pragma: no cover
    shap = None 
    SHAP_AVAILABLE = False


def explain(
    features: Sequence[float],
    model: Any | None = None,
    *,
    baseline: Sequence[float] | None = None,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Return up to ``top_k`` feature explanation dicts.

    Each dict: ``{feature, value, contribution, method}``.
    """
    vals = np.asarray(features, dtype=float)
    if baseline is not None:
        base = np.asarray(baseline, dtype=float)
    else:
        base = np.asarray([np.median(vals)]) if vals.size else np.asarray([0.0])

    # Prefer a real SHAP explanation when we have a model and shap installed.
    if model is not None and SHAP_AVAILABLE and _has_explainer(model):
        try:
            explainer = shap.TreeExplainer(model)
            sv = explainer.shap_values(np.asarray([vals]))
            # Handle list-of-classes output.
            if isinstance(sv, list):
                sv = sv[-1]
            contributions = np.asarray(sv[0])
            order = np.argsort(-np.abs(contributions))[:top_k]
            return [
                {
                    "feature": FEATURE_FIELDS[i],
                    "value": float(vals[i]),
                    "contribution": float(contributions[i]),
                    "method": "shap",
                }
                for i in order
                if i < len(FEATURE_FIELDS)
            ]
        except Exception as exc:
            logger.debug("SHAP computation failed (%s); using fallback.", exc)

    # Fallback: signed deviation from baseline, normalized by baseline scale.
    scale = float(np.std(base)) if base.size else 1.0
    scale = scale if scale != 0 else 1.0
    contributions = (vals - base) / scale
    order = np.argsort(-np.abs(contributions))[:top_k]
    return [
        {
            "feature": FEATURE_FIELDS[i],
            "value": float(vals[i]),
            "contribution": float(contributions[i]),
            "method": "fallback",
        }
        for i in order
        if i < len(FEATURE_FIELDS)
    ]


def _has_explainer(model: Any) -> bool:
    return hasattr(model, "get_booster") or hasattr(model, "predict_proba")


__all__ = ["explain", "SHAP_AVAILABLE"]