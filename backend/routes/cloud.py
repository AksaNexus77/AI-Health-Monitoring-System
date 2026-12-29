"""Cloud sync status route (v1). Syncer wired in milestone 6."""

from __future__ import annotations

import logging

from flask import Blueprint, jsonify

from ..app.db import get_session
from ..app.models import CloudSyncStatus
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.cloud")

bp = Blueprint("cloud", __name__, url_prefix="/api/v1/cloud")


@bp.route("/status", methods=["GET"])
def cloud_status():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    status = session.query(CloudSyncStatus).first()
    if status is None:
        return jsonify({"connected": False, "queued": 0, "last_error": None, "last_sync_at": None})
    return jsonify(
        {
            "connected": status.connected,
            "queued": status.queued,
            "last_error": status.last_error,
            "last_sync_at": status.last_sync_at.isoformat() + "Z" if status.last_sync_at else None,
        }
    )