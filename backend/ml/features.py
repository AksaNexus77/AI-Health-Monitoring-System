"""Feature engineering for AI-HMS.

The canonical 12-feature schema (stable order, used by the model, the DB and
the API) is defined here. Extra derived features (engineered) are computed in
``FEATURE_FIELDS``; anything added later must be appended with a matching
column in ``vitals_readings`` via a new migration.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

# The 12 features in canonical order.
FEATURE_FIELDS: list[str] = [
    "heart_rate",
    "spo2",
    "temperature",
    "hrv",
    "respiration_rate",
    "systolic_bp",
    "diastolic_bp",
    "pulse_pressure",
    "mean_arterial_pressure",
    "spo2_deficit",
    "temp_deviation",
    "hr_zone",
]

RISK_CLASSES: list[str] = ["normal", "warning", "critical"]

# Rule-based thresholds (warning, critical) per base vital. These are the
# fallbacks; the DB/alert layer may override. Documented in docs/ML_PIPELINE.md.
DEFAULT_THRESHOLDS: dict[str, dict[str, tuple[float, float]]] = {
    "heart_rate": {"warning": (60.0, 100.0), "critical": (40.0, 150.0)},
    "spo2": {"warning": (95.0, 100.0), "critical": (88.0, 101.0)},
    "temperature": {"warning": (36.1, 37.5), "critical": (35.0, 39.5)},
    "systolic_bp": {"warning": (90.0, 140.0), "critical": (70.0, 180.0)},
    "diastolic_bp": {"warning": (60.0, 90.0), "critical": (40.0, 120.0)},
    "respiration_rate": {"warning": (12.0, 20.0), "critical": (8.0, 30.0)},
}


def _bp(values: Mapping[str, Any]) -> tuple[float, float]:
    bp = values.get("blood_pressure") or {}
    if isinstance(bp, Mapping) and "systolic" in bp:
        return float(bp["systolic"]), float(bp.get("diastolic", 80))
    return float(values.get("systolic_bp", 120)), float(values.get("diastolic_bp", 80))


def extract_features(vitals: Mapping[str, Any]) -> list[float]:
    """Convert a raw vitals dict into the ordered 12-feature vector.

    Accepts either the flat feature keys or a nested ``blood_pressure`` mapping,
    mirroring the legacy input shape.
    """
    hr = float(vitals.get("heart_rate", 72))
    spo2 = float(vitals.get("spo2", 98))
    temp = float(vitals.get("temperature", 36.8))
    hrv = float(vitals.get("hrv", 40))
    resp = float(vitals.get("respiration_rate", 16))
    sys_p, dia_p = _bp(vitals)

    pulse_pressure = sys_p - dia_p
    mean_arterial = dia_p + pulse_pressure / 3.0
    spo2_deficit = 100.0 - spo2
    temp_deviation = abs(temp - 37.0)
    hr_zone = 1 if hr < 60 else (2 if hr < 100 else 3)

    return [
        hr,
        spo2,
        temp,
        hrv,
        resp,
        sys_p,
        dia_p,
        pulse_pressure,
        mean_arterial,
        spo2_deficit,
        temp_deviation,
        hr_zone,
    ]


def features_from_row(row: Mapping[str, Any]) -> list[float]:
    """Read the 12 features from a stored DB row (flat columns)."""
    mapping = {k: row.get(k) for k in FEATURE_FIELDS if k in row}
    # If the row is a VitalsReading ORM object, use attribute access.
    if not mapping and hasattr(row, "heart_rate"):
        mapping = {k: getattr(row, k, None) for k in FEATURE_FIELDS}
    mapping.setdefault("heart_rate", 72)
    mapping.setdefault("spo2", 98)
    mapping.setdefault("temperature", 36.8)
    mapping.setdefault("hrv", 40)
    mapping.setdefault("respiration_rate", 16)
    mapping.setdefault("systolic_bp", 120)
    mapping.setdefault("diastolic_bp", 80)
    return extract_features(mapping)


def to_record(features: Iterable[float]) -> dict[str, float]:
    """Pair the feature vector with its names."""
    return dict(zip(FEATURE_FIELDS, features, strict=False))


__all__ = [
    "FEATURE_FIELDS",
    "RISK_CLASSES",
    "DEFAULT_THRESHOLDS",
    "extract_features",
    "features_from_row",
    "to_record",
]