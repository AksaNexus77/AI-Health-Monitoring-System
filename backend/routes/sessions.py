"""Monitoring session routes (v1)."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify, request

from ..app.db import get_session
from ..app.models import MonitoringSession, Patient, utcnow
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.sessions")

bp = Blueprint("sessions", __name__, url_prefix="/api/v1/sessions")


def _session_out(s: MonitoringSession) -> dict[str, Any]:
    return {
        "id": s.id,
        "patient_id": s.patient_id,
        "started_by": s.started_by,
        "started_at": s.started_at.isoformat() + "Z",
        "ended_at": s.ended_at.isoformat() + "Z" if s.ended_at else None,
        "status": s.status,
        "sampling_interval_seconds": s.sampling_interval_seconds,
        "notes": s.notes,
    }


@bp.route("", methods=["GET"])
def list_sessions():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    patient_id = request.args.get("patient_id")
    session = get_session()
    stmt = session.query(MonitoringSession)
    if patient_id:
        stmt = stmt.filter(MonitoringSession.patient_id == patient_id)
    rows = stmt.order_by(MonitoringSession.started_at.desc()).limit(200).all()
    return jsonify({"count": len(rows), "sessions": [_session_out(s) for s in rows]})


@bp.route("", methods=["POST"])
def start_session():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    if not patient_id:
        return json_error("validation_error", "patient_id is required.", 422)
    session = get_session()
    if session.get(Patient, patient_id) is None:
        return json_error("not_found", "Patient not found.", 404)
    # Close any active session for this patient.
    active = session.query(MonitoringSession).filter_by(patient_id=patient_id, status="active").all()
    for s in active:
        s.status = "stopped"
        s.ended_at = utcnow()
    created = MonitoringSession(
        patient_id=patient_id,
        started_by=user["id"],
        status="active",
        sampling_interval_seconds=float(data.get("sampling_interval_seconds", 2.0)),
        notes=data.get("notes"),
    )
    session.add(created)
    session.commit()
    return jsonify({"session": _session_out(created)}), 201


@bp.route("/<string:session_id>/stop", methods=["POST"])
def stop_session(session_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    s = session.get(MonitoringSession, session_id)
    if s is None:
        return json_error("not_found", "Session not found.", 404)
    s.status = "stopped"
    s.ended_at = utcnow()
    if s.notes is None:
        s.notes = ""
    session.commit()
    return jsonify({"session": _session_out(s)})