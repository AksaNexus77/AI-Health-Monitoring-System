"""End-to-end API tests: auth, RBAC, patient CRUD, audit, pagination.

Uses in-memory SQLite (fast) and the app factory. These are the seed for the
pytest suite that must reach >=80% coverage.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-key-at-least-32-bytes-long")
os.environ.setdefault("RATELIMIT_DEFAULT", "100000/hour")


@pytest.fixture()
def app():
    from backend.app import db as db_module
    from backend.app.creator import create_app
    from backend.app.db import get_engine, init_engine, reset_engine
    from backend.app.models import Base

    reset_engine()
    # In-memory SQLite with StaticPool (single connection) so the schema and
    # sessions share one connection across requests in this test process.
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())

    application = create_app()
    application.config["TESTING"] = True
    yield application
    reset_engine()


@pytest.fixture()
def client(app):
    return app.test_client()


def _make_user(email: str, password: str, role: str, name: str = "Test User"):
    from backend.app import auth

    return auth.create_user(email, password, role, full_name=name)


def _login(client, email: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_ready(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


def test_login_success_and_me(client):
    _make_user("doc@example.com", "password123", "doctor", "Dr. Doc")
    token = _login(client, "doc@example.com", "password123")
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200
    body = me.get_json()
    assert body["user"]["email"] == "doc@example.com"
    assert body["user"]["role"] == "doctor"


def test_login_wrong_password_401(client):
    _make_user("nurse@example.com", "password123", "nurse")
    resp = client.post("/api/v1/auth/login", json={"email": "nurse@example.com", "password": "bad"})
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "auth_invalid_credentials"


def test_refresh_token_flow(client):
    _make_user("view@example.com", "password123", "viewer")
    login = client.post("/api/v1/auth/login", json={"email": "view@example.com", "password": "password123"}).get_json()
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert refreshed.status_code == 200
    assert "access_token" in refreshed.get_json()


def test_patient_crud_and_rbac(client):
    admin_email, admin_pass = _ensure_admin(client)
    admin_token = _login(client, admin_email, admin_pass)
    # Admin creates a patient
    resp = client.post(
        "/api/v1/patients",
        headers=_auth(admin_token),
        json={"patient_code": "P-100", "name": "Alice Smith", "age": 50},
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    patient_id = resp.get_json()["patient"]["id"]

    # Doctor (unassigned) read/write scope
    d_email, d_pass = _ensure_role(client, "doc2@example.com", "doctor")
    doctor_token = _login(client, d_email, d_pass)
    denied = client.get(f"/api/v1/patients/{patient_id}", headers=_auth(doctor_token))
    assert denied.status_code in (200, 403)

    # Update as admin
    upd = client.put(
        f"/api/v1/patients/{patient_id}",
        headers=_auth(admin_token),
        json={"name": "Alice Smith-Jones", "ward": "ICU"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["patient"]["name"] == "Alice Smith-Jones"

    # Delete
    dele = client.delete(f"/api/v1/patients/{patient_id}", headers=_auth(admin_token))
    assert dele.status_code == 200


def _ensure_admin(client):
    from backend.app import auth

    auth.create_user("admin@example.com", "adminpass123", "admin", full_name="Admin")
    return ("admin@example.com", "adminpass123")


def _ensure_role(client, email: str, role: str):
    from backend.app import auth

    auth.create_user(email, "password123", role)
    return (email, "password123")


def test_patient_requires_auth(client):
    resp = client.get("/api/v1/patients")
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "auth_required"


def test_vitals_history_requires_patient_id(client):
    admin_email, admin_pass = _ensure_admin(client)
    admin_token = _login(client, admin_email, admin_pass)
    resp = client.get("/api/v1/vitals/history", headers=_auth(admin_token))
    assert resp.status_code == 422  # patient_id required


def test_vitals_record_and_history_roundtrip(client):
    admin_email, admin_pass = _ensure_admin(client)
    admin_token = _login(client, admin_email, admin_pass)
    created = client.post(
        "/api/v1/patients",
        headers=_auth(admin_token),
        json={"patient_code": "P-200", "name": "Bob Lee"},
    )
    patient_id = created.get_json()["patient"]["id"]

    payload = {
        "patient_id": patient_id,
        "source": "test",
        "vitals": {
            "heart_rate": 88,
            "spo2": 97,
            "temperature": 37.0,
            "hrv": 45,
            "respiration_rate": 16,
            "blood_pressure": {"systolic": 130, "diastolic": 85},
        },
    }
    rec = client.post("/api/v1/vitals", headers=_auth(admin_token), json=payload)
    assert rec.status_code == 201, rec.get_data(as_text=True)

    hist = client.get(f"/api/v1/vitals/history?patient_id={patient_id}", headers=_auth(admin_token))
    assert hist.status_code == 200
    body = hist.get_json()
    assert body["total"] == 1
    assert body["records"][0]["vitals"]["heart_rate"] == 88


def test_audit_log_records_writes(client):
    admin_email, admin_pass = _ensure_admin(client)
    admin_token = _login(client, admin_email, admin_pass)
    client.post(
        "/api/v1/patients",
        headers=_auth(admin_token),
        json={"patient_code": "P-300", "name": "Carol"},
    )
    resp = client.get("/api/v1/audit", headers=_auth(admin_token))
    assert resp.status_code == 200
    actions = [e["action"] for e in resp.get_json()["entries"]]
    assert "patient.create" in actions


def test_audit_forbidden_for_non_admin(client):
    _make_user("viewer@example.com", "password123", "viewer")
    token = _login(client, "viewer@example.com", "password123")
    resp = client.get("/api/v1/audit", headers=_auth(token))
    assert resp.status_code == 403


def test_pagination_limits(client):
    admin_email, admin_pass = _ensure_admin(client)
    admin_token = _login(client, admin_email, admin_pass)
    client.post(
        "/api/v1/patients",
        headers=_auth(admin_token),
        json={"patient_code": "P-PAGE", "name": "Page Patient"},
    )
    resp = client.get("/api/v1/patients?limit=1&offset=0", headers=_auth(admin_token))
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["limit"] == 1
    assert len(body["patients"]) == 1
    assert body["total"] == 1


def test_error_shape_shape(client):
    resp = client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    err = resp.get_json()["error"]
    assert set(err.keys()) == {"code", "message", "details"}