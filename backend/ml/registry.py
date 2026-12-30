"""Versioned model registry backed by Postgres/SQLite.

Stores model metadata, metrics, feature schema, classes and drift baselines.
Only one version is active at a time; activating a version flips the flag and
commits atomically.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from ..app.db import get_session
from ..app.models import ModelVersion, utcnow
from .features import FEATURE_FIELDS, RISK_CLASSES

logger = logging.getLogger("AI-HMS.ml.registry")


def _to_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def create_model_version(
    *,
    version: str,
    model_type: str,
    metrics: dict[str, Any],
    feature_schema: list[str] | None = None,
    classes: list[str] | None = None,
    artifact_uri: str | None = None,
    drift_baseline: dict[str, Any] | None = None,
    notes: str | None = None,
    activate: bool = True,
) -> ModelVersion:
    """Insert a new model version, optionally making it the active one."""
    session = get_session()
    try:
        if activate:
            session.query(ModelVersion).filter(ModelVersion.is_active.is_(True)).update(
                {ModelVersion.is_active: False}, synchronize_session=False
            )
        mv = ModelVersion(
            version=version,
            model_type=model_type,
            is_active=activate,
            train_date=utcnow(),
            trained_at=utcnow(),
            metrics=metrics,
            feature_schema=feature_schema or list(FEATURE_FIELDS),
            classes=classes or list(RISK_CLASSES),
            artifact_uri=artifact_uri,
            drift_baseline=drift_baseline,
            notes=notes,
        )
        session.add(mv)
        session.commit()
        logger.info("Registered model version %s (active=%s)", version, activate)
        return mv
    except Exception:
        session.rollback()
        raise


def get_active_model() -> ModelVersion | None:
    session = get_session()
    return session.query(ModelVersion).filter(ModelVersion.is_active.is_(True)).first()


def get_model(version: str) -> ModelVersion | None:
    session = get_session()
    return session.query(ModelVersion).filter(ModelVersion.version == version).first()


def list_models() -> list[ModelVersion]:
    session = get_session()
    return session.query(ModelVersion).order_by(ModelVersion.trained_at.desc()).all()


__all__ = [
    "create_model_version",
    "get_active_model",
    "get_model",
    "list_models",
]