"""Seed demo data: users, a patient, and an initial rule/model.

Usage:
    python -m scripts.seed            # after migrations (alembic upgrade head)
    python scripts/seed.py           # direct execution

Idempotent: existing users/patients are left intact.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "backend"))

import backend.app.db as db_module  # noqa: E402
from backend.app import auth  # noqa: E402
from backend.app.db import get_engine, init_engine, reset_engine  # noqa: E402
from backend.app.models import (  # noqa: E402
    AlertRule,
    Base,
    Patient,
    utcnow,
)
from backend.ml.features import FEATURE_FIELDS, RISK_CLASSES  # noqa: E402
from backend.ml.registry import create_model_version  # noqa: E402


def ensure_user(email: str, password: str, role: str, name: str) -> None:
    if auth.get_user_by_email(email) is None:
        auth.create_user(email, password, role, full_name=name, persist=True)
        print(f"created user {email} ({role})")


def ensure_patient(code: str, name: str, **kwargs) -> None:
    session = db_module.get_session()
    if session.query(Patient).filter_by(patient_code=code).first() is None:
        p = Patient(patient_code=code, name=name, created_at=utcnow(), updated_at=utcnow(), **kwargs)
        session.add(p)
        session.commit()
        print(f"created patient {code} ({name})")


def ensure_rule(**kwargs) -> None:
    session = db_module.get_session()
    if session.query(AlertRule).filter_by(name=kwargs.get("name")).first() is None:
        session.add(AlertRule(**kwargs))
        session.commit()
        print(f"created rule {kwargs.get('name')}")


def _seed_readings() -> None:
    """Insert a handful of demo vitals for P-001 if none exist."""
    from backend.app.db import get_session
    from backend.app.models import VitalsReading, utcnow
    from backend.ml.explain import explain
    from datetime import timedelta

    session = get_session()
    patient = session.query(Patient).filter_by(patient_code="P-001").first()
    if patient is None:
        return
    existing = session.query(VitalsReading).filter_by(patient_id=patient.id).count()
    if existing > 0:
        print(f"  ({existing} readings already present for P-001)")
        return
    now = utcnow()
    for i in range(12):
        hr = 72 + (i % 5) - 2
        spo2 = 98 - (i % 3)
        fever = 36.8 if i < 10 else 38.6  # last couple show a fever
        features = [float(hr), float(spo2), fever, 45.0, 16.0, 122.0, 80.0, 42.0, 94.0, 100.0 - spo2, abs(fever - 37.0), 2]
        explanations = explain(features)
        session.add(VitalsReading(
            patient_id=patient.id, source="seed", timestamp=now - timedelta(minutes=12 - i),
            heart_rate=float(hr), spo2=float(spo2), temperature=fever, hrv=45.0, respiration_rate=16.0,
            systolic_bp=122.0, diastolic_bp=80.0, pulse_pressure=42.0, mean_arterial_pressure=94.0,
            spo2_deficit=100.0 - spo2, temp_deviation=abs(fever - 37.0), hr_zone=2,
            risk_level="warning" if i >= 10 else "normal",
            risk_score=0.4 if i >= 10 else 0.05,
            confidence=0.9,
            quality={"overall_quality": 0.95, "simulation": 0.95},
            explanations=explanations,
        ))
    session.commit()
    print("seeded 12 readings for P-001")
    _seed_demo_alert(patient)


def _seed_demo_alert(patient) -> None:
    """Insert a demo alert so the alerts panel is non-empty."""
    from backend.app.db import get_session
    from backend.app.models import Alert, utcnow

    session = get_session()
    if session.query(Alert).filter_by(patient_id=patient.id).first() is not None:
        return
    session.add(Alert(
        patient_id=patient.id,
        rule_id=None,
        severity="warning",
        title="Fever",
        message="Temperature critically elevated: 38.6°C (warning range)",
        metric="temperature",
        value=38.6,
        threshold=37.5,
        fired_at=utcnow(),
        metadata_={"source": "seed"},
    ))
    session.commit()
    print("seeded 1 demo alert for P-001")


def ensure_model(version: str = "v-seed-1") -> None:
    from backend.app.models import ModelVersion

    session = db_module.get_session()
    if session.query(ModelVersion).filter_by(version=version).first() is None:
        create_model_version(
            version=version,
            model_type="rule_based",
            metrics={"note": "seed baseline (rule-based)"},
            feature_schema=list(FEATURE_FIELDS),
            classes=list(RISK_CLASSES),
            notes="seeded baseline; retrain via train_model.py",
            activate=True,
        )
        print(f"registered model {version}")


def main() -> int:
    reset_engine()
    init_engine(type(db_module.get_config().database)(url=__import__("os").environ.get("DATABASE_URL", "sqlite:///./data/ai_hms.db")))
    Base.metadata.create_all(get_engine())

    ensure_user("admin@ai-hms.local", "adminpass123", "admin", "System Admin")
    ensure_user("doctor@ai-hms.local", "docpass123", "doctor", "Dr. Sarah Chen")
    ensure_user("nurse@ai-hms.local", "nursepass123", "nurse", "Nurse Jane")
    ensure_user("viewer@ai-hms.local", "viewerpass123", "viewer", "Guest Viewer")

    ensure_patient("P-001", "John Doe", age=45, gender="Male", diagnosis="Hypertension, Type-2 Diabetes",
                   physician="Dr. Sarah Chen", ward="Cardiology ICU – Room 4B")
    _seed_readings()

    ensure_rule(name="Tachycardia", metric="heart_rate", operator=">", threshold=100,
              severity="warning", cooldown_seconds=60, channels=["websocket"], escalate_after_minutes=5)
    ensure_rule(name="Severe Hypoxemia", metric="spo2", operator="<", threshold=88,
              severity="critical", cooldown_seconds=60, channels=["websocket", "email"],
              escalate_after_minutes=3)
    ensure_rule(name="High Fever", metric="temperature", operator=">", threshold=39.5,
              severity="critical", cooldown_seconds=120, channels=["websocket"])

    ensure_model()
    print("seed complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())