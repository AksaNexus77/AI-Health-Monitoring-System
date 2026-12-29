"""Audit log read route (v1)."""

from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from ..app.db import get_session
from ..app.models import AuditLog
from ..app.security import get_current_user, json_error, paginate_args

logger = logging.getLogger("AI-HMS.routes.audit")

bp = Blueprint("audit", __name__, url_prefix="/api/v1/audit")


@bp.route("", methods=["GET"])
def list_audit():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    if user.get("role") not in {"admin"} and not user.get("is_superuser"):
        return json_error("forbidden", "Only admins can read the audit log.", 403)

    limit, offset = paginate_args(default_limit=50, max_limit=200)
    patient_id = request.args.get("patient_id")
    action = request.args.get("action")
    session = get_session()
    stmt = session.query(AuditLog)
    if patient_id:
        stmt = stmt.filter(AuditLog.patient_id == patient_id)
    if action:
        stmt = stmt.filter(AuditLog.action == action)
    total = stmt.count()
    rows = stmt.order_by(AuditLog.at.desc()).offset(offset).limit(limit).all()
    return jsonify(
        {
            "count": len(rows),
            "total": total,
            "entries": [
                {
                    "id": e.id,
                    "at": e.at.isoformat() + "Z",
                    "actor_id": e.actor_id,
                    "actor_email": e.actor_email,
                    "action": e.action,
                    "resource_type": e.resource_type,
                    "resource_id": e.resource_id,
                    "patient_id": e.patient_id,
                    "outcome": e.outcome,
                    "detail": e.detail,
                }
                for e in rows
            ],
        }
    )