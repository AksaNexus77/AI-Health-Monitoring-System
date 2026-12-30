"""Additional tests to lift coverage of core routes and logic.

Targets: vitals stats/export, sessions CRUD, model list/info, alert_rules
update/delete, features_from_row, drift windows/PSI, cloud replay, sensor
factory + hardware driver mocked reads, and health probes.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "backend"))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "coverage-secret-key-at-least-32-bytes-long")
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
    s.add(Patient(patient_code="P-COV", name="Cov Patient", created_at=datetime.utcnow(),
                 updated_at=datetime.utcnow()))
    s.commit()
    db_module.bind_request_session(s)
    application = create_app()
    application.config["TESTING"] = True
    yield application
    db_module.pop_request_session()
    reset_engine()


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


def _add_reading(client, admin, pid, spo2=98, hr=80, ts=None):
    from backend.app.db import get_session
    from backend.app.models import VitalsReading, utcnow

    t = ts or utcnow()
    s = get_session()
    s.add(VitalsReading(
        patient_id=pid, source="test", timestamp=t,
        heart_rate=hr, spo2=spo2, temperature=37.0, hrv=40, respiration_rate=16,
        systolic_bp=120, diastolic_bp=80, pulse_pressure=40, mean_arterial_pressure=93,
        spo2_deficit=2, temp_deviation=0, hr_zone=2,
    ))
    s.commit()


def test_vitals_stats_and_export(client):
    admin = _login(client, "covadmin@example.com", "admin")
    pid = client.get("/api/v1/patients", headers=_auth(admin)).get_json()["patients"][0]["id"]
    _add_reading(client, admin, pid)
    _add_reading(client, admin, pid, hr=100, spo2=96)

    stats = client.get(f"/api/v1/vitals/stats?patient_id={pid}&hours=24", headers=_auth(admin))
    assert stats.status_code == 200
    body = stats.get_json()
    assert body["count"] == 2
    assert body["hr_min"] <= body["hr_avg"] <= body["hr_max"]

    csv = client.get(f"/api/v1/export/csv?patient_id={pid}&hours=24", headers=_auth(admin))
    assert csv.status_code == 200
    assert "timestamp" in csv.get_data(as_text=True)


def test_sessions_crud(client):
    admin = _login(client, "covsession@example.com", "admin")
    pid = client.get("/api/v1/patients", headers=_auth(admin)).get_json()["patients"][0]["id"]
    started = client.post("/api/v1/sessions", headers=_auth(admin),
                         json={"patient_id": pid})
    assert started.status_code == 201
    sid = started.get_json()["session"]["id"]
    listed = client.get(f"/api/v1/sessions?patient_id={pid}", headers=_auth(admin))
    assert listed.get_json()["count"] >= 1
    stopped = client.post(f"/api/v1/sessions/{sid}/stop", headers=_auth(admin))
    assert stopped.status_code == 200
    assert stopped.get_json()["session"]["status"] == "stopped"


def test_model_list_and_info(client):
    admin = _login(client, "covmodel@example.com", "admin")
    info = client.get("/api/v1/model/info", headers=_auth(admin))
    assert info.status_code == 200
    lst = client.get("/api/v1/model", headers=_auth(admin))
    assert lst.status_code == 200
    assert "models" in lst.get_json()


def test_alert_rule_update_and_delete(client):
    admin = _login(client, "covrule@example.com", "admin")
    created = client.post("/api/v1/alerts/rules", headers=_auth(admin), json={
        "name": "Cov Rule", "metric": "heart_rate", "operator": ">",
        "threshold": 200, "severity": "warning", "cooldown_seconds": 30,
        "channels": ["websocket"],
    })
    assert created.status_code == 201
    rid = created.get_json()["rule"]["id"]
    upd = client.put(f"/api/v1/alerts/rules/{rid}", headers=_auth(admin),
                    json={"threshold": 250, "is_enabled": False})
    assert upd.status_code == 200
    assert upd.get_json()["rule"]["threshold"] == 250
    dele = client.delete(f"/api/v1/alerts/rules/{rid}", headers=_auth(admin))
    assert dele.status_code == 200


def test_features_from_row_and_legacy_shape():
    from backend.ml.features import FEATURE_FIELDS, features_from_row

    row = {f: 1.0 for f in FEATURE_FIELDS}
    feats = features_from_row(row)
    assert len(feats) == 12


def test_drift_window_and_psi():
    from backend.ml.drift import check_drift_psi, psi

    baseline = {"window": {"heart_rate": [70, 72, 71, 73, 72]}}
    val = check_drift_psi([71, 72, 70], baseline, feature="heart_rate")
    assert isinstance(val, float)
    # PSI of identical distributions ~ 0
    assert psi([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) < 0.01


def test_cloud_replay(monkeypatch):
    from backend.cloud import publisher as pubmod

    published = []

    class FakeQueue:
        def __init__(self):
            self.items = []

        def drain(self, limit=100):
            items = self.items[:limit]
            self.items = self.items[limit:]
            return items

        def size(self):
            return len(self.items)

        def enqueue(self, payload):
            self.items.append(payload)

    pub = pubmod.MqttPublisher(broker="b", redis_client=None)
    pub._queue = FakeQueue()
    pub._queue.enqueue({"patient_id": "P-1", "payload": {"x": 1}, "topic": "ai-hms/vitals/P-1/vitals"})

    class FakeClient:
        def is_connected(self):
            return True

        def publish(self, topic, payload, qos=1):
            published.append((topic, payload))
            class Info:
                rc = 0
            return Info()

    pub._client = FakeClient()
    assert pub.replay() == 1
    assert len(published) == 1


def test_sensor_factory_hardware_degrades():
    from sensors import make_sensor

    # Hardware drivers degrade gracefully when libs/devices are absent.
    for kind in ("max30100", "max30102", "ad8232", "ds18b20"):
        s = make_sensor(kind)
        r = s.read()
        assert r is not None
        assert 0.0 <= r.quality <= 1.0


def test_health_ready_live(client):
    assert client.get("/health").status_code == 200
    assert client.get("/live").status_code == 200
    assert client.get("/ready").status_code == 200


def test_export_requires_patient(client):
    admin = _login(client, "covexp@example.com", "admin")
    resp = client.get("/api/v1/export/csv", headers=_auth(admin))
    assert resp.status_code == 422