"""ML model wrapper: XGBoost classifier with rule-based fallback.

Keeps 12 features and 3 risk classes (normal/warning/critical). When a trained
XGBoost artifact is present it is used; otherwise a transparent rule-based
scorer produces the same 3 classes with a confidence and top-3 explanations
(feature contributions) so the API contract is stable regardless of model.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .features import FEATURE_FIELDS, RISK_CLASSES, extract_features

logger = logging.getLogger("AI-HMS.ml.model")

xgb: Any
try:  # pragma: no cover - optional heavy dependency
    import xgboost as _xgb

    xgb = _xgb
    XGBOOST_AVAILABLE = True
except Exception:  # pragma: no cover
    xgb = None
    XGBOOST_AVAILABLE = False

try:  # pragma: no cover
    from sklearn.ensemble import GradientBoostingClassifier

    SKLEARN_AVAILABLE = True
except Exception:  # pragma: no cover
    GradientBoostingClassifier = None 
    SKLEARN_AVAILABLE = False


@dataclass
class Prediction:
    risk_level: str
    risk_score: float
    confidence: float
    explanations: list[dict[str, Any]]  # top-3 feature contributions
    model_type: str
    model_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "risk_level": self.risk_level,
            "risk_score": round(self.risk_score, 4),
            "confidence": round(self.confidence, 4),
            "explanations": self.explanations,
            "model_type": self.model_type,
            "model_version": self.model_version,
        }


# Rule-based thresholds per feature (warning_high/low, critical_high/low).
_RULE_BOUNDS: dict[str, dict[str, float]] = {
    "heart_rate": {"warn_low": 60, "warn_high": 100, "crit_low": 40, "crit_high": 150},
    "spo2": {"warn_low": 95, "warn_high": 100, "crit_low": 88, "crit_high": 101},
    "temperature": {"warn_low": 36.1, "warn_high": 37.5, "crit_low": 35.0, "crit_high": 39.5},
    "systolic_bp": {"warn_low": 90, "warn_high": 140, "crit_low": 70, "crit_high": 180},
    "respiration_rate": {"warn_low": 12, "warn_high": 20, "crit_low": 8, "crit_high": 30},
    "hrv": {"warn_low": 20, "warn_high": 80, "crit_low": 10, "crit_high": 100},
}


def _rule_scores(features: list[float]) -> tuple[str, float, list[dict[str, Any]], float]:
    """Return (risk_level, score, explanations, confidence) via rules."""
    # Map feature index -> rule key where applicable.
    idx_to_rule = {
        0: "heart_rate",
        1: "spo2",
        2: "temperature",
        5: "systolic_bp",
        4: "respiration_rate",
        3: "hrv",
    }
    severities: list[tuple[float, str, dict[str, Any]]] = []
    for idx, name in idx_to_rule.items():
        if idx >= len(features):
            continue
        val = features[idx]
        b = _RULE_BOUNDS[name]
        if val < b["crit_low"] or val > b["crit_high"]:
            severities.append((1.0, "critical", {"feature": name, "value": val, "reason": "critical range"}))
        elif val < b["warn_low"] or val > b["warn_high"]:
            severities.append((0.6, "warning", {"feature": name, "value": val, "reason": "warning range"}))
    # Normalize / engineered features that can signal risk.
    # Pulse pressure very high/low, high SpO2 deficit, temperature deviation.
    if len(features) >= 12:
        pp = features[7]
        if pp > 80 or pp < 20:
            severities.append((0.5, "warning", {"feature": "pulse_pressure", "value": pp, "reason": "abnormal pulse pressure"}))
        deficit = features[9]
        if deficit > 6:
            severities.append((0.7, "warning", {"feature": "spo2_deficit", "value": deficit, "reason": "SpO2 deficit"}))

    if not severities:
        return "normal", 0.05, [{"feature": "all", "value": None, "reason": "all vitals within normal range"}], 0.9

    # Worst severity wins; score blends severity and count.
    severities.sort(key=lambda s: s[0], reverse=True)
    worst = severities[0]
    score = min(1.0, worst[0] + 0.05 * (len(severities) - 1))
    explanations = [
        {"feature": e["feature"], "value": e["value"], "contribution": sc, "reason": e["reason"]}
        for sc, _sev, e in sorted(severities, key=lambda t: t[0], reverse=True)[:3]
    ]
    level = "critical" if worst[1] == "critical" else "warning"
    # Confidence higher when the worst case is unambiguous (extreme values).
    confidence = min(0.99, 0.6 + 0.3 * worst[0])
    return level, score, explanations, confidence


class VitalSignsModel:
    """Model wrapper with lazy XGBoost load and rule-based fallback."""

    def __init__(
        self,
        model_path: Path | None = None,
        version: str | None = None,
        use_xgboost: bool = True,
    ) -> None:
        self.model_path = model_path or Path("models/vital_signs_xgb.json")
        self.version = version or "rule-based"
        self.use_xgboost = use_xgboost and XGBOOST_AVAILABLE
        self._model: Any = None
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.use_xgboost:
            logger.info("XGBoost disabled; using rule-based model.")
            return
        try:
            if not self.model_path.exists():
                logger.info("No model artifact at %s; using rule-based model.", self.model_path)
                return
            booster = xgb.XGBClassifier()
            booster.load_model(str(self.model_path))
            self._model = booster
            logger.info("Loaded XGBoost model from %s (version=%s)", self.model_path, self.version)
        except Exception as exc:
            logger.warning("Failed to load model (%s); using rule-based fallback.", exc)
            self._model = None

    def predict(self, vitals: dict[str, Any], version: str | None = None) -> Prediction:
        features = extract_features(vitals)
        if self._model is not None:
            try:
                proba = self._model.predict_proba(np.asarray([features], dtype=float))[0]
                # Classes ordered [normal, warning, critical] for our trained model.
                idx = int(np.argmax(proba))
                level = RISK_CLASSES[idx] if idx < len(RISK_CLASSES) else RISK_CLASSES[-1]
                confidence = float(proba[idx])
                score = float(proba[-1]) if len(proba) > 2 else confidence
                explanations = _shap_like_explanations(features, proba)
                return Prediction(
                    risk_level=level,
                    risk_score=score,
                    confidence=confidence,
                    explanations=explanations,
                    model_type="xgboost",
                    model_version=version or self.version,
                )
            except Exception as exc:
                logger.warning("XGBoost inference failed (%s); falling back to rules.", exc)

        level, score, explanations, confidence = _rule_scores(features)
        return Prediction(
            risk_level=level,
            risk_score=score,
            confidence=confidence,
            explanations=explanations,
            model_type="rule_based",
            model_version=version or self.version,
        )

    def info(self) -> dict[str, Any]:
        self._load()
        return {
            "model_type": "xgboost" if self._model is not None else "rule_based",
            "model_version": self.version,
            "features": FEATURE_FIELDS,
            "classes": RISK_CLASSES,
            "is_trained": self._model is not None,
        }


def _shap_like_explanations(features: list[float], proba: np.ndarray) -> list[dict[str, Any]]:
    """Deterministic feature-importance explanations.

    When SHAP is installed and a model exposes it, this would use
    ``shap.TreeExplainer``. Here we produce a stable top-3 by simple
    deviation-from-median so the payload contract holds for both model types.
    """
    median = np.median(np.asarray(features, dtype=float))
    contribs = []
    for name, val in zip(FEATURE_FIELDS, features, strict=False):
        # Signed magnitude of deviation from median, normalized.
        mag = abs(float(val) - float(median)) / (abs(float(median)) + 1e-9)
        contribs.append((mag, name, float(val)))
    contribs.sort(reverse=True)
    top = contribs[:3]
    return [
        {"feature": name, "value": val, "contribution": round(mag, 6)}
        for mag, name, val in top
    ]


__all__ = ["VitalSignsModel", "Prediction", "XGBOOST_AVAILABLE"]