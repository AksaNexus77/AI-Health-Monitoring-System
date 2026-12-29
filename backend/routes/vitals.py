"""Vitals reading routes (v1) with pagination + legacy alias."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from flask import Blueprint, jsonify, request

from ..app.db import get_session
from ..app.models import VitalsReading, utcnow
from ..app.security import get_current_user, json_error, paginate_args

logger = logging.getLogger("AI-HMS.routes.vitals")

bp = Blueprint("vitals", __name__, url_prefix="/api/v1/vitals")

# 12 canonical features, order matches ml/features.py
FEATURE_FIELDS = [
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


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _reading_out(r: VitalsReading) -> dict[str, Any]:
    return {
        "id": r.id,
        "patient_id": r.patient_id,
        "session_id": r.session_id,
        "source": r.source,
        "timestamp": r.timestamp.isoformat() + "Z",
        "vitals": {k: getattr(r, k) for k in FEATURE_FIELDS},
        "blood_pressure": {
            "systolic": r.systolic_bp,
            "diastolic": r.diastolic_bp,
        },
        "risk_level": r.risk_level,
        "risk_score": r.risk_score,
        "confidence": r.confidence,
        "explanations": r.explanations,
        "model_version": r.model_version,
        "quality": r.quality,
        "device_status": r.device_status,
    }


@bp.route("/latest", methods=["GET"])
def latest():
    """Latest reading for a patient (or the most recent across accessible)."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)

    patient_id = request.args.get("patient_id")
    session = get_session()
    stmt = session.query(VitalsReading)
    if patient_id:
        stmt = stmt.filter(VitalsReading.patient_id == patient_id)
    stmt = stmt.order_by(VitalsReading.timestamp.desc()).limit(1)
    row = stmt.first()
    if row is None:
        return json_error("not_found", "No vitals readings yet.", 404)
    return jsonify(_reading_out(row))


@bp.route("/history", methods=["GET"])
def history():
    """Paginated vitals history for a patient within a time range."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)

    patient_id = request.args.get("patient_id")
    if not patient_id:
        return json_error("validation_error", "patient_id is required.", 422)

    limit, offset = paginate_args(default_limit=50, max_limit=500)
    hours = request.args.get("hours", type=int) or 24
    since = request.args.get("since", type=str)
    if since:
        since_dt = _parse_dt(since)
        if since_dt is None:
            return json_error("validation_error", "Invalid 'since' timestamp.", 422)
    else:
        since_dt = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=hours)

    session = get_session()
    stmt = session.query(VitalsReading).filter(
        VitalsReading.patient_id == patient_id,
        VitalsReading.timestamp >= since_dt,
    )
    total = stmt.count()
    rows = stmt.order_by(VitalsReading.timestamp.desc()).offset(offset).limit(limit).all()
    return jsonify(
        {
            "count": len(rows),
            "total": total,
            "limit": limit,
            "offset": offset,
            "patient_id": patient_id,
            "records": [_reading_out(r) for r in rows],
        }
    )


@bp.route("/stats", methods=["GET"])
def stats():
    """Aggregated statistics for a patient over a range."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)

    patient_id = request.args.get("patient_id")
    if not patient_id:
        return json_error("validation_error", "patient_id is required.", 422)
    hours = request.args.get("hours", type=int) or 24
    since_dt = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=hours)

    session = get_session()
    from sqlalchemy import func

    stmt = session.query(
        func.count(VitalsReading.id),
        func.avg(VitalsReading.heart_rate),
        func.min(VitalsReading.heart_rate),
        func.max(VitalsReading.heart_rate),
        func.avg(VitalsReading.spo2),
        func.avg(VitalsReading.temperature),
        func.avg(VitalsReading.systolic_bp),
        func.avg(VitalsReading.diastolic_bp),
        func.avg(VitalsReading.respiration_rate),
        func.avg(VitalsReading.hrv),
    ).filter(
        VitalsReading.patient_id == patient_id,
        VitalsReading.timestamp >= since_dt,
    )
    row = stmt.first()
    result = {
        "count": int(row[0] or 0),
        "hr_avg": round(row[1], 2) if row[1] is not None else None,
        "hr_min": row[2],
        "hr_max": row[3],
        "spo2_avg": round(row[4], 2) if row[4] is not None else None,
        "temp_avg": round(row[5], 2) if row[5] is not None else None,
        "sys_avg": round(row[6], 2) if row[6] is not None else None,
        "dia_avg": round(row[7], 2) if row[7] is not None else None,
        "resp_avg": round(row[8], 2) if row[8] is not None else None,
        "hrv_avg": round(row[9], 2) if row[9] is not None else None,
        "patient_id": patient_id,
        "window_hours": hours,
    }
    return jsonify(result)


@bp.route("", methods=["POST"])
def record():
    """Record a new reading (used by device ingestion / simulation)."""
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)

    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    if not patient_id:
        return json_error("validation_error", "patient_id is required.", 422)

    vitals = data.get("vitals", data)
    try:
        reading = VitalsReading(
            id=__import__("uuid").uuid4().hex,
            patient_id=patient_id,
            session_id=data.get("session_id"),
            source=data.get("source", "api"),
            timestamp=data.get("timestamp")
            and _parse_dt(data["timestamp"])
            or utcnow(),
            heart_rate=float(vitals["heart_rate"]),
            spo2=float(vitals["spo2"]),
            temperature=float(vitals["temperature"]),
            hrv=float(vitals.get("hrv", 40)),
            respiration_rate=float(vitals.get("respiration_rate", 16)),
            systolic_bp=float(vitals["blood_pressure"]["systolic"]) if "blood_pressure" in vitals else float(vitals.get("systolic_bp", 120)),
            diastolic_bp=float(vitals["blood_pressure"]["diastolic"]) if "blood_pressure" in vitals else float(vitals.get("diastolic_bp", 80)),
            pulse_pressure=float(vitals.get("pulse_pressure", 0)) or 0,
            mean_arterial_pressure=float(vitals.get("mean_arterial_pressure", 0)) or 0,
            spo2_deficit=float(vitals.get("spo2_deficit", 0)) or 0,
            temp_deviation=float(vitals.get("temp_deviation", 0)) or 0,
            hr_zone=int(vitals.get("hr_zone", 1)),
            ecg_samples=vitals.get("ecg_samples"),
            device_status=data.get("device_status"),
            risk_level=data.get("risk_level", "normal"),
            risk_score=float(data.get("risk_score", 0.0)),
            confidence=data.get("confidence"),
            explanations=data.get("explanations"),
            model_version=data.get("model_version"),
            quality=data.get("quality"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        return json_error("validation_error", f"Invalid vitals payload: {exc}", 422)

    session = get_session()
    session.add(reading)
    session.commit()
    return jsonify(_reading_out(reading)), 201


@bp.route("/<string:reading_id>", methods=["GET"])
def get_reading(reading_id: str):
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    session = get_session()
    row = session.get(VitalsReading, reading_id)
    if row is None:
        return json_error("not_found", "Reading not found.", 404)
    return jsonify(_reading_out(row))