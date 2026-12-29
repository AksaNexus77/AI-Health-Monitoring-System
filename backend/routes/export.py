"""CSV export routes (v1). Keeps the legacy ``/api/export/csv`` contract."""

from __future__ import annotations

import csv
import io
import logging
from datetime import UTC, datetime, timedelta

from flask import Blueprint, Response, request

from ..app.db import get_session
from ..app.models import VitalsReading
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.export")

bp = Blueprint("export", __name__, url_prefix="/api/v1/export")

HEADER = [
    "timestamp",
    "patient_id",
    "heart_rate",
    "spo2",
    "temperature",
    "hrv",
    "sys_bp",
    "dia_bp",
    "respiration",
    "risk_level",
    "risk_score",
]


def _export_csv(patient_id: str, since: datetime) -> str:
    session = get_session()
    rows = (
        session.query(VitalsReading)
        .filter(VitalsReading.patient_id == patient_id, VitalsReading.timestamp >= since)
        .order_by(VitalsReading.timestamp.asc())
        .all()
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    for r in rows:
        writer.writerow(
            [
                r.timestamp.isoformat() + "Z",
                r.patient_id,
                r.heart_rate,
                r.spo2,
                r.temperature,
                r.hrv,
                r.systolic_bp,
                r.diastolic_bp,
                r.respiration_rate,
                r.risk_level,
                r.risk_score,
            ]
        )
    return out.getvalue()


@bp.route("/csv", methods=["GET"])
def export_csv():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    patient_id = request.args.get("patient_id")
    if not patient_id:
        return json_error("validation_error", "patient_id is required.", 422)
    hours = request.args.get("hours", type=int) or 24
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=hours)
    csv_data = _export_csv(patient_id, since)
    filename = f"vitals_{patient_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename={filename}"},
    )