"""API tests for alert rules, escalation and silence endpoints."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "api-alert-secret-key-at-least-32-bytes-long")


@pytest.fixture()
def app():
    from backend.app import db as db_module
    from backend.app.creator import create_app
    from backend.app.db import get_engine, init_engine, reset_engine
    from backend.app.models import Base, Patient

    reset_engine()
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())
    # Seed a patient so alerts can reference it.
    from backend.app.db import get_session

    s = get_session()
    s.add(Patient(patient_code="P-API", name="API Patient", created_at=__import__("datetime").datetime.utcnow(),
                 updated_at=__import__("datetime").datetime.utcnow()))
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


def _login(client, email, password, role):
    from backend.app import auth

    auth.create_user(email, password, role, full_name="U")
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_create_and_list_rule(client):
    token = _login(client, "admin@example.com", "password123", "admin")
    resp = client.post(
        "/api/v1/alerts/rules",
        headers=_auth(token),
        json={
            "name": "High HR",
            "metric": "heart_rate",
            "operator": ">",
            "threshold": 150,
            "severity": "critical",
            "cooldown_seconds": 60,
            "channels": ["websocket"],
        },
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    rule_id = resp.get_json()["rule"]["id"]

    lst = client.get("/api/v1/alerts/rules", headers=_auth(token))
    assert lst.status_code == 200
    assert any(r["id"] == rule_id for r in lst.get_json()["rules"])


def test_rule_requires_permission(client):
    token = _login(client, "viewer@example.com", "password123", "viewer")
    resp = client.post(
        "/api/v1/alerts/rules",
        headers=_auth(token),
        json={"name": "x", "metric": "hr", "operator": ">", "threshold": 1, "severity": "warning"},
    )
    assert resp.status_code == 403


def test_evaluate_endpoint_fires(client):
    admin = _login(client, "admin2@example.com", "password123", "admin")
    client.post(
        "/api/v1/alerts/rules",
        headers=_auth(admin),
        json={"name": "SpO2 low", "metric": "spo2", "operator": "<", "threshold": 90,
              "severity": "critical", "cooldown_seconds": 0, "channels": ["websocket"]},
    )
    # get patient id
    pats = client.get("/api/v1/patients", headers=_auth(admin)).get_json()["patients"]
    pid = pats[0]["id"]
    resp = client.post(
        "/api/v1/alerts/evaluate",
        headers=_auth(admin),
        json={"patient_id": pid, "values": {"spo2": 85, "heart_rate": 80, "temperature": 37,
                                          "hrv": 40, "respiration_rate": 16,
                                          "blood_pressure": {"systolic": 120, "diastolic": 80}}},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["count"] == 1
    assert body["fired"][0]["metric"] == "spo2"


def test_silence_create_and_list(client):
    admin = _login(client, "admin3@example.com", "password123", "admin")
    pats = client.get("/api/v1/patients", headers=_auth(admin)).get_json()["patients"]
    pid = pats[0]["id"]
    resp = client.post(
        "/api/v1/alerts/silence",
        headers=_auth(admin),
        json={"patient_id": pid, "starts_at": "2026-01-01T00:00:00Z",
              "ends_at": "2026-12-31T00:00:00Z", "reason": "maintenance"},
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    lst = client.get("/api/v1/alerts/silence?patient_id=" + pid, headers=_auth(admin))
    assert lst.status_code == 200
    assert lst.get_json()["count"] == 1


def test_alert_ack_flow(client):
    admin = _login(client, "admin4@example.com", "password123", "admin")
    # create patient
    p = client.post("/api/v1/patients", headers=_auth(admin),
                    json={"patient_code": "P-ACK", "name": "Ack Patient"}).get_json()["patient"]
    # create a critical rule and fire
    client.post("/api/v1/alerts/rules", headers=_auth(admin),
                json={"name": "Low SpO2", "metric": "spo2", "operator": "<", "threshold": 90,
                      "severity": "critical", "cooldown_seconds": 0, "channels": ["websocket"]})
    ev = client.post("/api/v1/alerts/evaluate", headers=_auth(admin),
                     json={"patient_id": p["id"], "values": {"spo2": 80, "heart_rate": 80,
                            "temperature": 37, "hrv": 40, "respiration_rate": 16,
                            "blood_pressure": {"systolic": 120, "diastolic": 80}}}).get_json()
    alert_id = ev["fired"][0]["id"]
    # ack
    ack = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=_auth(admin))
    assert ack.status_code == 200
    assert ack.get_json()["alert"]["acknowledged_at"] is not None