"""ML pipeline: features, model, registry, SHAP explanations, drift."""

from __future__ import annotations

from .features import FEATURE_FIELDS, RISK_CLASSES, extract_features
from .model import Prediction, VitalSignsModel
from .registry import create_model_version, get_active_model, list_models

__all__ = [
    "FEATURE_FIELDS",
    "RISK_CLASSES",
    "extract_features",
    "VitalSignsModel",
    "Prediction",
    "create_model_version",
    "get_active_model",
    "list_models",
]