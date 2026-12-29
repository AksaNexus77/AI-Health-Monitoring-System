"""Patient CRUD routes (RBAC-scoped, audited).

All mutations require ``patient:write`` (or admin) and an assignment for
non-admin users. Reads require ``patient:read``. Every write writes an audit
log entry. Patient IDs are internal UUIDs; ``patient_code`` is the public
human-readable identifier.
"""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify, request

from ..app import auth
from ..app.audit import audit_from_request
from ..app.db import get_session
from ..app.models import Patient, PatientAssignment, utcnow
from ..app.security import get_current_user

logger = logging.getLogger("AI-HMS.routes.patients")

bp = Blueprint("patients", __name__, url_prefix="/api/v1/patients")


def _err(code: str, message: str, status: int, details: Any = None):
    return jsonify({"error": {"code": code, "message": message, "details": details or {}}}), status


def _require_permission(user: dict[str, Any], permission: str):
    if not auth.has_permission(user, permission):
        return _err("forbidden", "Insufficient permission.", 403)
    return None


def _get_patient_or_404(patient_id: str) -> tuple[Patient | None, Any]:
    session = get_session()
    patient = session.get(Patient, patient_id)
    if patient is None:
        return None, _err("not_found", "Patient not found.", 404)
    return patient, None


def _patient_out(p: Patient) -> dict[str, Any]:
    return {
        "id": p.id,
        "patient_code": p.patient_code,
        "name": p.name,
        "age": p.age,
        "gender": p.gender,
        "mrn": p.mrn,
        "diagnosis": p.diagnosis,
        "physician": p.physician,
        "ward": p.ward,
        "admitted_at": p.admitted_at.isoformat() + "Z" if p.admitted_at else None,
        "is_active": p.is_active,
        "created_at": p.created_at.isoformat() + "Z",
        "updated_at": p.updated_at.isoformat() + "Z",
    }


def _ensure_assignment(user: dict[str, Any], patient_id: str, *, can_write: bool) -> Any:
    """Return None if allowed, else an error response."""
    if user.get("is_superuser") or user.get("role") == "admin":
        return None
    if not can_write and auth.has_permission(user, "patient:read"):
        # Readers may view any patient (read-only ward access).
        return None
    session = get_session()
    assignment = session.query(PatientAssignment).filter_by(
        user_id=user["id"], patient_id=patient_id
    ).first()
    if assignment is None or (can_write and not assignment.can_write):
        return _err("forbidden", "You are not assigned to this patient.", 403)
    return None


@bp.route("", methods=["GET"])
def list_patients():
    """List patients (filtered by assignment for non-admins). Paginated."""
    user = get_current_user()
    if user is None:
        return _err("auth_required", "Authentication required.", 401)

    limit = min(int(request.args.get("limit", 50)), 200)
    offset = max(int(request.args.get("offset", 0)), 0)
    query = request.args.get("q")

    session = get_session()
    stmt = session.query(Patient)
    if user.get("role") not in {"admin"} and not user.get("is_superuser"):
        assigned = session.query(PatientAssignment.patient_id).filter_by(user_id=user["id"]).subquery()
        stmt = stmt.filter(Patient.id.in_(assigned))
    if query:
        stmt = stmt.filter(Patient.name.ilike(f"%{query}%") | Patient.patient_code.ilike(f"%{query}%"))
    total = stmt.count()
    rows = stmt.order_by(Patient.patient_code).offset(offset).limit(limit).all()
    return jsonify({"count": len(rows), "total": total, "limit": limit, "offset": offset, "patients": [_patient_out(r) for r in rows]})


@bp.route("/<string:patient_id>", methods=["GET"])
def get_patient(patient_id: str):
    user = get_current_user()
    if user is None:
        return _err("auth_required", "Authentication required.", 401)
    patient, err = _get_patient_or_404(patient_id)
    if err:
        return err
    assert patient is not None
    denied = _ensure_assignment(user, patient_id, can_write=False)
    if denied:
        return denied
    return jsonify({"patient": _patient_out(patient)})


@bp.route("", methods=["POST"])
def create_patient():
    user = get_current_user()
    if user is None:
        return _err("auth_required", "Authentication required.", 401)
    denied = _require_permission(user, "patient:write")
    if denied:
        return denied

    data = request.get_json(silent=True) or {}
    code = data.get("patient_code")
    name = data.get("name")
    if not code or not name:
        return _err("validation_error", "patient_code and name are required.", 422)

    session = get_session()
    try:
        patient = Patient(
            patient_code=code,
            name=name,
            age=data.get("age"),
            gender=data.get("gender"),
            mrn=data.get("mrn"),
            diagnosis=data.get("diagnosis"),
            physician=data.get("physician"),
            ward=data.get("ward"),
            admitted_at=utcnow() if data.get("admitted") else None,
        )
        session.add(patient)
        session.flush()
        audit_from_request(
            session,
            action="patient.create",
            resource_type="patient",
            user=user,
            resource_id=patient.id,
            patient_id=patient.id,
            detail={"patient_code": patient.patient_code, "name": patient.name},
        )
        session.commit()
        return jsonify({"patient": _patient_out(patient)}), 201
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to create patient: %s", exc)
        return _err("create_failed", "Could not create patient (duplicate code?).", 409)


@bp.route("/<string:patient_id>", methods=["PUT"])
def update_patient(patient_id: str):
    user = get_current_user()
    if user is None:
        return _err("auth_required", "Authentication required.", 401)
    denied = _require_permission(user, "patient:write")
    if denied:
        return denied

    patient, err = _get_patient_or_404(patient_id)
    if err:
        return err
    assert patient is not None
    denied = _ensure_assignment(user, patient_id, can_write=True)
    if denied:
        return denied

    data = request.get_json(silent=True) or {}
    editable = {"name", "age", "gender", "mrn", "diagnosis", "physician", "ward"}
    session = get_session()
    try:
        for field in editable:
            if field in data:
                setattr(patient, field, data[field])
        session.flush()
        audit_from_request(
            session,
            action="patient.update",
            resource_type="patient",
            user=user,
            resource_id=patient.id,
            patient_id=patient.id,
            detail={"changed": [f for f in editable if f in data]},
        )
        session.commit()
        return jsonify({"patient": _patient_out(patient)})
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to update patient: %s", exc)
        return _err("update_failed", "Could not update patient.", 409)


@bp.route("/<string:patient_id>", methods=["DELETE"])
def delete_patient(patient_id: str):
    user = get_current_user()
    if user is None:
        return _err("auth_required", "Authentication required.", 401)
    denied = _require_permission(user, "patient:write")
    if denied:
        return denied

    patient, err = _get_patient_or_404(patient_id)
    if err:
        return err
    assert patient is not None
    denied = _ensure_assignment(user, patient_id, can_write=True)
    if denied:
        return denied

    session = get_session()
    try:
        audit_from_request(
            session,
            action="patient.delete",
            resource_type="patient",
            user=user,
            resource_id=patient.id,
            patient_id=patient.id,
        )
        session.delete(patient)
        session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to delete patient: %s", exc)
        return _err("delete_failed", "Could not delete patient.", 409)