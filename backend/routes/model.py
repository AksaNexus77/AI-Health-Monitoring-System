"""Model info routes (v1). Registry wired in milestone 4; returns latest known."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify

from ..app.db import get_session
from ..app.models import ModelVersion
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.model")

bp = Blueprint("model", __name__, url_prefix="/api/v1/model")


def _model_out(m: ModelVersion) -> dict[str, Any]:
    return {
        "id": m.id,
        "version": m.version,
        "model_type": m.model_type,
        "is_active": m.is_active,
        "train_date": m.train_date.isoformat() + "Z",
        "trained_at": m.trained_at.isoformat() + "Z",
        "metrics": m.metrics,
        "feature_schema": m.feature_schema,
        "classes": m.classes,
        "artifact_uri": m.artifact_uri,
        "notes": m.notes,
    }


@bp.route("/info", methods=["GET"])
def model_info():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    model = session.query(ModelVersion).filter(ModelVersion.is_active.is_(True)).first()
    if model is None:
        return jsonify({"model": None, "message": "No active model trained yet."})
    return jsonify({"model": _model_out(model)})


@bp.route("", methods=["GET"])
def list_models():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    rows = session.query(ModelVersion).order_by(ModelVersion.trained_at.desc()).all()
    return jsonify({"count": len(rows), "models": [_model_out(r) for r in rows]})