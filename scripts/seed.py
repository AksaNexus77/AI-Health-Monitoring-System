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
        auth.create_user(email, password, role, full_name=name)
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