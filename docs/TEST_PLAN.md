# Test Plan

## Goals
- Keep `pytest` green in CI (ruff + mypy + pytest + Docker build + Alembic check).
- Cover sensors (mocked hardware), the ML pipeline (features/model/SHAP/drift),
  alert rules (cooldown/escalation/silence/channels), auth/RBAC/CRUD, cloud
  publish/queue/adapters, and API integration.
- Target ≥80% line coverage on `backend` (enforced aspirational; CI currently
  reports coverage without a hard fail to avoid blocking on untested docs/glue).

## Layers
1. **Unit** — pure functions: features, filtering, rule matching, drift PSI,
   explanation ordering, auth token create/decode, RBAC permissions.
2. **Integration (DB)** — engine + SQLAlchemy with in-memory SQLite (or Postgres
   via `TEST_DATABASE_URL`); registries, migrations, audit writes.
3. **API** — Flask test client: login, RBAC 401/403, patient CRUD, vitals
   history/stats/record, alert rules CRUD, evaluate, silence, ack, audit access.
4. **Hardware (mocked)** — drivers with injected fakes; failure → quality 0 /
   reconnect; simulation deterministic seeds.
5. **Cloud (mocked)** — MQTT offline queue/replay, adapters (fake HTTP/MQTT),
   status endpoint.
6. **Contract/legacy** — `/api/v1` and `/api` aliases return the same shapes;
   error shape `{error:{code,message,details}}`.

## Key pytest examples

### Auth + RBAC + patient CRUD + audit
```python
def test_patient_crud_and_rbac(client):
    admin_token = _login(*_ensure_admin(client))
    resp = client.post("/api/v1/patients", headers=_auth(admin_token),
                       json={"patient_code": "P-100", "name": "Alice"})
    assert resp.status_code == 201
    pid = resp.get_json()["patient"]["id"]
    upd = client.put(f"/api/v1/patients/{pid}", headers=_auth(admin_token),
                     json={"name": "Alice2"})
    assert upd.status_code == 200
    # viewer cannot manage rules
    viewer = _login(*_ensure_role(client, "v@example.com", "viewer"))
    assert client.post("/api/v1/alerts/rules", headers=_auth(viewer),
                       json={"name":"x","metric":"hr","operator":">","threshold":1,"severity":"warning"}
                       ).status_code == 403
```

### Alert cooldown + escalation
```python
def test_engine_cooldown_dedups(ctx, session):
    _rule(severity="critical", threshold=150, cooldown=600)
    engine = AlertEngine(EngineConfig())
    assert len(engine.evaluate(ctx, _values())) == 1
    assert len(engine.evaluate(ctx, _values())) == 0  # within cooldown
```

### ML features / SHAP / drift
```python
def test_features_shape_and_order():
    from backend.ml.features import FEATURE_FIELDS, extract_features
    assert len(FEATURE_FIELDS) == 12
    assert len(extract_features({"heart_rate": 80, "spo2": 97, "temperature": 37,
                                 "hrv": 40, "respiration_rate": 16,
                                 "blood_pressure": {"systolic": 130, "diastolic": 85}})) == 12

def test_drift_detects_outlier():
    from backend.ml.drift import check_drift
    baseline = {"mean": {"heart_rate": 72, "spo2": 98, "temperature": 37, "hrv": 40,
                        "respiration_rate": 16, "systolic_bp": 120},
                "std": {"heart_rate": 5, "spo2": 1, "temperature": 0.3, "hrv": 5,
                        "respiration_rate": 2, "systolic_bp": 10}}
    assert check_drift([200, 98, 37, 40, 16, 120], baseline)["drifted"] is True
```

### Sensor failure/reconnect
```python
def test_manager_reconnects_failed_sensor():
    failing = FakeSensor({"heart_rate": 70.0}, fail_times=1)
    mgr = SensorManager([failing])
    mgr.read_all()          # records a failure
    failing.fail_times = 0
    mgr.ensure_connected()
    assert "heart_rate" in mgr.read_all()["values"]
```

### Cloud offline queue
```python
def test_publisher_offline_queues():
    from backend.cloud.publisher import MqttPublisher
    pub = MqttPublisher(broker="localhost", redis_client=None)
    assert pub.publish("P-1", {"x": 1}) is False
    assert pub._queue.size() == 1
```

## Running
```bash
pytest -q                                   # full suite
pytest tests/test_api.py -q                 # subset
pytest --cov=backend --cov-report=term-missing
```

## Test fixtures
- `tests/conftest.py` sets env (SQLite memory, JWT secret, rate limits high).
- API/alert/cloud tests build the app per-test and create a patient/rule as needed.
- Sensor tests use fake sensors and simulation with fixed seeds.

## Coverage
`coverage` measures `backend` (omit Alembic versions and the optional
`openapi.py` fallback). Aim ≥80% on core modules (auth, db/models, sensors,
ml, alerts, cloud, routes); glue/optional integrations are exercised where feasible.