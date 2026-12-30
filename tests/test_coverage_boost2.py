"""Targeted coverage tests: vitals edges, alerts dismiss, model with registry, hardware mocks."""

from __future__ import annotations

import os
import sys
from datetime import UTC, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "backend"))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "cov2-secret-key-at-least-32-bytes-long")
os.environ.setdefault("RATELIMIT_DEFAULT", "100000/hour")


@pytest.fixture()
def app():
    from backend.app import db as db_module
    from backend.app.creator import create_app
    from backend.app.db import get_engine, init_engine, reset_engine
    from backend.app.models import Base, Patient

    reset_engine()
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())
    s = db_module.get_session()
    s.add(Patient(patient_code="P-X", name="X", created_at=datetime_utc(), updated_at=datetime_utc()))
    s.commit()
    db_module.bind_request_session(s)
    application = create_app()
    application.config["TESTING"] = True
    yield application
    db_module.pop_request_session()
    reset_engine()


def datetime_utc():
    import datetime as _dt

    return _dt.datetime.utcnow()


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, email, role):
    from backend.app import auth

    auth.create_user(email, "password123", role, full_name="U")
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert r.status_code == 200
    return r.get_json()["access_token"]


def _auth(t):
    return {"Authorization": f"Bearer {t}"}


def _pid(client, admin):
    return client.get("/api/v1/patients", headers=_auth(admin)).get_json()["patients"][0]["id"]


def test_vitals_record_validation(client):
    admin = _login(client, "v1@example.com", "admin")
    # missing patient_id -> 422
    assert client.post("/api/v1/vitals", headers=_auth(admin),
                      json={"vitals": {"heart_rate": 70}}).status_code == 422
    # missing required vital key -> 422
    pid = _pid(client, admin)
    resp = client.post("/api/v1/vitals", headers=_auth(admin),
                      json={"patient_id": pid, "vitals": {"heart_rate": 70}})
    assert resp.status_code == 422


def test_vitals_latest_and_get(client):
    admin = _login(client, "v2@example.com", "admin")
    pid = _pid(client, admin)
    from backend.app.db import get_session
    from backend.app.models import VitalsReading, utcnow

    s = get_session()
    r = VitalsReading(patient_id=pid, source="test", timestamp=utcnow(),
                     heart_rate=88, spo2=97, temperature=37, hrv=40, respiration_rate=16,
                     systolic_bp=120, diastolic_bp=80, pulse_pressure=40,
                     mean_arterial_pressure=93, spo2_deficit=3, temp_deviation=0, hr_zone=2)
    s.add(r)
    s.commit()
    latest = client.get(f"/api/v1/vitals/latest?patient_id={pid}", headers=_auth(admin))
    assert latest.status_code == 200
    assert latest.get_json()["vitals"]["heart_rate"] == 88
    one = client.get(f"/api/v1/vitals/{r.id}", headers=_auth(admin))
    assert one.status_code == 200
    assert one.get_json()["id"] == r.id


def test_vitals_history_since_filter(client):
    admin = _login(client, "v3@example.com", "admin")
    pid = _pid(client, admin)
    from backend.app.db import get_session
    from backend.app.models import VitalsReading, utcnow

    s = get_session()
    now = utcnow()
    for i in range(3):
        s.add(VitalsReading(patient_id=pid, source="test", timestamp=now - timedelta(minutes=i),
                           heart_rate=70 + i, spo2=98, temperature=37, hrv=40, respiration_rate=16,
                           systolic_bp=120, diastolic_bp=80, pulse_pressure=40,
                           mean_arterial_pressure=93, spo2_deficit=2, temp_deviation=0, hr_zone=2))
    s.commit()
    since = (now - timedelta(minutes=1)).isoformat() + "Z"
    hist = client.get(f"/api/v1/vitals/history?patient_id={pid}&since={since}",
                     headers=_auth(admin))
    assert hist.status_code == 200
    assert hist.get_json()["count"] == 2


def test_alerts_dismiss(client):
    admin = _login(client, "v4@example.com", "admin")
    pid = _pid(client, admin)
    # create a fired alert directly
    from backend.app.db import get_session
    from backend.app.models import Alert, AlertRule, utcnow

    s = get_session()
    rule = AlertRule(name="R", metric="heart_rate", operator=">", threshold=1,
                    severity="critical", cooldown_seconds=0, channels=["websocket"])
    s.add(rule)
    s.commit()
    a = Alert(patient_id=pid, rule_id=rule.id, severity="critical", title="t",
             message="m", metric="heart_rate", value=5, threshold=1, fired_at=utcnow())
    s.add(a)
    s.commit()
    aid = a.id
    resp = client.delete(f"/api/v1/alerts/{aid}", headers=_auth(admin))
    assert resp.status_code == 200
    assert resp.get_json()["alert"]["resolved_at"] is not None


def test_model_info_with_registry_model(client):
    admin = _login(client, "v5@example.com", "admin")
    from datetime import datetime

    from backend.app.db import get_session
    from backend.app.models import ModelVersion
    from backend.ml.features import FEATURE_FIELDS, RISK_CLASSES

    s = get_session()
    s.add(ModelVersion(version="v-cov1", model_type="rule_based", is_active=True,
                     train_date=datetime.now(UTC).replace(tzinfo=None),
                     trained_at=datetime.now(UTC).replace(tzinfo=None),
                     metrics={"accuracy": 0.9}, feature_schema=list(FEATURE_FIELDS),
                     classes=list(RISK_CLASSES)))
    s.commit()
    info = client.get("/api/v1/model/info", headers=_auth(admin))
    assert info.status_code == 200
    assert info.get_json()["model"]["version"] == "v-cov1"


def test_hardware_driver_mocked_read(monkeypatch):
    """MAX30100 with a mocked bus returns plausible HR/SpO2 and quality."""
    import sensors.max30100 as m30100

    class _FakeSmbus2:
        class SMBus:
            def __init__(self, bus): pass

            def write_byte_data(self, *a): pass

            def read_i2c_block_data(self, addr, reg, n):
                return [0x40, 0x01, 0x00]

    monkeypatch.setattr(m30100, "smbus2", _FakeSmbus2)

    s = m30100.MAX30100Sensor()
    assert s.connect() is True
    r = s.read()
    assert "heart_rate" in r.values
    assert 0.0 <= r.quality <= 1.0
    s.disconnect()