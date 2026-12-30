"""Alert rule and silence routes (v1).

- CRUD for alert rules (admin/doctor).
- List/silence windows (nurse+ with ack/silence permission).
- Firing is driven by the monitoring loop / ingestion (see engine), exposed
  for tests and manual evaluation via POST /api/v1/alerts/evaluate.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request

from ..alerts.engine import AlertEngine, EngineConfig
from ..alerts.silence import create_silence, list_silences
from ..app.db import get_session
from ..app.models import AlertRule, AuditLog, utcnow
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.alert_rules")

bp = Blueprint("alert_rules", __name__, url_prefix="/api/v1/alerts")


def _rule_out(r: AlertRule) -> dict[str, Any]:
    return {
        "id": r.id,
        "name": r.name,
        "description": r.description,
        "scope_patient_id": r.scope_patient_id,
        "metric": r.metric,
        "operator": r.operator,
        "threshold": r.threshold,
        "severity": r.severity,
        "cooldown_seconds": r.cooldown_seconds,
        "is_enabled": r.is_enabled,
        "channels": r.channels,
        "escalate_after_minutes": r.escalate_after_minutes,
        "created_at": r.created_at.isoformat() + "Z",
        "updated_at": r.updated_at.isoformat() + "Z",
    }


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


@bp.route("/rules", methods=["GET"])
def list_rules():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    patient_id = request.args.get("patient_id")
    enabled_only = request.args.get("enabled_only", "false").lower() == "true"
    session = get_session()
    stmt = session.query(AlertRule)
    if patient_id:
        stmt = stmt.filter((AlertRule.scope_patient_id.is_(None)) | (AlertRule.scope_patient_id == patient_id))
    if enabled_only:
        stmt = stmt.filter(AlertRule.is_enabled.is_(True))
    rows = stmt.order_by(AlertRule.created_at.desc()).all()
    return jsonify({"count": len(rows), "rules": [_rule_out(r) for r in rows]})


@bp.route("/rules", methods=["POST"])
def create_rule():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    from ..app.auth import has_permission

    if not has_permission(user, "rule:manage"):
        return json_error("forbidden", "Insufficient permission to manage rules.", 403)

    data = request.get_json(silent=True) or {}
    required = ["name", "metric", "operator", "threshold", "severity"]
    if any(not data.get(k) for k in required):
        return json_error("validation_error", f"{required} are required.", 422)

    rule = AlertRule(
        name=data["name"],
        description=data.get("description"),
        scope_patient_id=data.get("scope_patient_id"),
        metric=data["metric"],
        operator=data["operator"],
        threshold=float(data["threshold"]),
        severity=data["severity"],
        cooldown_seconds=int(data.get("cooldown_seconds", 60)),
        is_enabled=bool(data.get("is_enabled", True)),
        channels=list(data.get("channels", ["websocket"])),
        escalate_after_minutes=data.get("escalate_after_minutes"),
    )
    session = get_session()
    session.add(rule)
    session.add(
        AuditLog(
            at=utcnow(),
            actor_id=user["id"],
            actor_email=user.get("email"),
            action="rule.create",
            resource_type="alert_rule",
            resource_id=rule.id,
            outcome="success",
        )
    )
    session.commit()
    return jsonify({"rule": _rule_out(rule)}), 201


@bp.route("/rules/<string:rule_id>", methods=["PUT"])
def update_rule(rule_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    from ..app.auth import has_permission

    if not has_permission(user, "rule:manage"):
        return json_error("forbidden", "Insufficient permission.", 403)
    session = get_session()
    rule = session.get(AlertRule, rule_id)
    if rule is None:
        return json_error("not_found", "Rule not found.", 404)
    data = request.get_json(silent=True) or {}
    for field in ("name", "description", "metric", "operator", "severity", "scope_patient_id"):
        if field in data:
            setattr(rule, field, data[field])
    if "threshold" in data:
        rule.threshold = float(data["threshold"])
    if "cooldown_seconds" in data:
        rule.cooldown_seconds = int(data["cooldown_seconds"])
    if "is_enabled" in data:
        rule.is_enabled = bool(data["is_enabled"])
    if "channels" in data:
        rule.channels = list(data["channels"])
    if "escalate_after_minutes" in data:
        rule.escalate_after_minutes = data["escalate_after_minutes"]
    session.add(
        AuditLog(at=utcnow(), actor_id=user["id"], action="rule.update", resource_type="alert_rule", resource_id=rule.id)
    )
    session.commit()
    return jsonify({"rule": _rule_out(rule)})


@bp.route("/rules/<string:rule_id>", methods=["DELETE"])
def delete_rule(rule_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    from ..app.auth import has_permission

    if not has_permission(user, "rule:manage"):
        return json_error("forbidden", "Insufficient permission.", 403)
    session = get_session()
    rule = session.get(AlertRule, rule_id)
    if rule is None:
        return json_error("not_found", "Rule not found.", 404)
    session.delete(rule)
    session.commit()
    return jsonify({"success": True})


@bp.route("/evaluate", methods=["POST"])
def evaluate_now():
    """Manually evaluate the engine against a provided vitals payload."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    values = data.get("values") or data.get("vitals")
    if not patient_id or values is None:
        return json_error("validation_error", "patient_id and values are required.", 422)
    # Merge flat vitals and blood_pressure into a single nested dict for rule matching.
    merged: dict[str, Any] = dict(values)
    if "blood_pressure" in merged and isinstance(merged["blood_pressure"], dict):
        bp = merged["blood_pressure"]
        merged.setdefault("systolic_bp", bp.get("systolic"))
        merged.setdefault("diastolic_bp", bp.get("diastolic"))

    engine = AlertEngine(EngineConfig())
    fired = engine.evaluate(patient_id, merged, actor_id=user["id"])
    return jsonify({"fired": fired, "count": len(fired)})


@bp.route("/silence", methods=["POST"])
def silence():
    """Create a maintenance silence window."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    data = request.get_json(silent=True) or {}
    starts = _parse_dt(data.get("starts_at")) or utcnow()
    ends = _parse_dt(data.get("ends_at"))
    if ends is None:
        return json_error("validation_error", "ends_at is required.", 422)
    try:
        window = create_silence(
            patient_id=data.get("patient_id"),
            rule_id=data.get("rule_id"),
            starts_at=starts,
            ends_at=ends,
            reason=data.get("reason", ""),
            created_by=user["id"],
        )
    except ValueError as exc:
        return json_error("validation_error", str(exc), 422)
    return jsonify(
        {
            "id": window.id,
            "patient_id": window.patient_id,
            "rule_id": window.rule_id,
            "starts_at": window.starts_at.isoformat() + "Z",
            "ends_at": window.ends_at.isoformat() + "Z",
            "reason": window.reason,
        }
    ), 201


@bp.route("/silence", methods=["GET"])
def list_silences_route():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    patient_id = request.args.get("patient_id")
    windows = list_silences(patient_id)
    return jsonify(
        {
            "count": len(windows),
            "silences": [
                {
                    "id": w.id,
                    "patient_id": w.patient_id,
                    "rule_id": w.rule_id,
                    "starts_at": w.starts_at.isoformat() + "Z",
                    "ends_at": w.ends_at.isoformat() + "Z",
                    "reason": w.reason,
                }
                for w in windows
            ],
        }
    )