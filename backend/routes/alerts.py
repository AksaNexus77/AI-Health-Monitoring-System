"""Alert routes (v1): list/ack/silence. Rules engine wired in milestone 5."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify, request

from ..app.db import get_session
from ..app.models import Alert, utcnow
from ..app.security import get_current_user, json_error, paginate_args

logger = logging.getLogger("AI-HMS.routes.alerts")

bp = Blueprint("alerts", __name__, url_prefix="/api/v1/alerts")


def _alert_out(a: Alert) -> dict[str, Any]:
    return {
        "id": a.id,
        "patient_id": a.patient_id,
        "rule_id": a.rule_id,
        "severity": a.severity,
        "title": a.title,
        "message": a.message,
        "metric": a.metric,
        "value": a.value,
        "threshold": a.threshold,
        "fired_at": a.fired_at.isoformat() + "Z",
        "acknowledged_at": a.acknowledged_at.isoformat() + "Z" if a.acknowledged_at else None,
        "acknowledged_by": a.acknowledged_by,
        "escalated_at": a.escalated_at.isoformat() + "Z" if a.escalated_at else None,
        "resolved_at": a.resolved_at.isoformat() + "Z" if a.resolved_at else None,
        "metadata": a.metadata_,
    }


@bp.route("", methods=["GET"])
def list_alerts():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    limit, offset = paginate_args(default_limit=50, max_limit=200)
    patient_id = request.args.get("patient_id")
    status = request.args.get("status")  # open | acknowledged | resolved | all

    session = get_session()
    stmt = session.query(Alert)
    if patient_id:
        stmt = stmt.filter(Alert.patient_id == patient_id)
    if status == "open":
        stmt = stmt.filter(Alert.acknowledged_at.is_(None), Alert.resolved_at.is_(None))
    elif status == "acknowledged":
        stmt = stmt.filter(Alert.acknowledged_at.is_not(None))
    elif status == "resolved":
        stmt = stmt.filter(Alert.resolved_at.is_not(None))
    elif status == "acknowledged_and_unresolved":
        stmt = stmt.filter(Alert.acknowledged_at.is_not(None), Alert.resolved_at.is_(None))

    total = stmt.count()
    rows = stmt.order_by(Alert.fired_at.desc()).offset(offset).limit(limit).all()
    return jsonify({"count": len(rows), "total": total, "alerts": [_alert_out(r) for r in rows]})


@bp.route("/<string:alert_id>/acknowledge", methods=["POST"])
def acknowledge(alert_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    alert = session.get(Alert, alert_id)
    if alert is None:
        return json_error("not_found", "Alert not found.", 404)
    if alert.acknowledged_at is not None:
        return jsonify({"alert": _alert_out(alert), "message": "Already acknowledged."})
    from ..app.models import AuditLog

    alert.acknowledged_at = utcnow()
    alert.acknowledged_by = user["id"]
    session.add(
        AuditLog(
            at=utcnow(),
            actor_id=user["id"],
            actor_email=user.get("email"),
            action="alert.acknowledge",
            resource_type="alert",
            resource_id=alert.id,
            patient_id=alert.patient_id,
            outcome="success",
        )
    )
    session.commit()
    return jsonify({"alert": _alert_out(alert)})


@bp.route("/<string:alert_id>", methods=["DELETE"])
def dismiss(alert_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    alert = session.get(Alert, alert_id)
    if alert is None:
        return json_error("not_found", "Alert not found.", 404)
    alert.resolved_at = utcnow()
    session.commit()
    return jsonify({"alert": _alert_out(alert)})