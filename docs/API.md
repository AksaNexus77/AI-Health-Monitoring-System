# AI-HMS API Reference (v1)

Base URL: `http://host/api/v1` (production behind nginx). Legacy `/api/*` aliases
are deprecated but still work (return `Deprecation` / `Sunset` headers).

All authenticated requests require:
`Authorization: Bearer <access_token>`

Errors are consistent:
```json
{ "error": { "code": "validation_error", "message": "...", "details": {} } }
```

Pagination uses `limit` (default 50, max 200) and `offset` (default 0). List
responses include `count`, `total`, `limit`, `offset`.

## Auth

| Method | Path | Body / Notes |
|-------|------|--------------|
| POST | `/auth/login` | `{email, password}` → `{access_token, refresh_token, token_type, expires_in, user}` |
| POST | `/auth/refresh` | `{refresh_token}` → `{access_token}` |
| GET | `/auth/me` | current user |
| POST | `/auth/logout` | audits logout (client drops tokens) |

Roles: `admin`, `doctor`, `nurse`, `viewer`.

## Patients

| Method | Path | Notes |
|-------|------|--------------|
| GET | `/patients` | list (paged, filtered by assignment for non-admins; `q` search) |
| POST | `/patients` | create (needs `patient:write`) |
| GET | `/patients/{id}` | read |
| PUT | `/patients/{id}` | update (`name, age, gender, mrn, diagnosis, physician, ward`) |
| DELETE | `/patients/{id}` | delete (cascade) |

## Vitals

| Method | Path | Notes |
|-------|------|------|
| GET | `/vitals/latest?patient_id=` | latest reading |
| GET | `/vitals/history?patient_id=&hours=&limit=&offset=&since=` | paginated history |
| GET | `/vitals/stats?patient_id=&hours=` | aggregates (avg/min/max) |
| POST | `/vitals` | record a reading (device/ingestion) |

A reading stores the 12 canonical features plus metadata (`risk_level`,
`risk_score`, `confidence`, `explanations`, `model_version`, `quality`,
`device_status`).

## Alerts

| Method | Path | Notes |
|-------|------|------|
| GET | `/alerts?patient_id=&status=&limit=&offset=` | list (`open`, `acknowledged`, `resolved`) |
| POST | `/alerts/{id}/acknowledge` | acknowledge (audit) |
| DELETE | `/alerts/{id}` | dismiss/resolve |
| POST | `/alerts/evaluate` | run the rules engine against `{patient_id, values}` (manual/testing) |
| GET | `/alerts/rules` | list rules |
| POST | `/alerts/rules` | create rule (`rule:manage`) |
| PUT | `/alerts/rules/{id}` | update rule |
| DELETE | `/alerts/rules/{id}` | delete rule |
| POST | `/alerts/silence` | create maintenance silence `{patient_id?, rule_id?, starts_at, ends_at, reason}` |
| GET | `/alerts/silence?patient_id=` | list silences |

## Model

| Method | Path | Notes |
|-------|------|------|
| GET | `/model/info` | active model version, metrics, feature schema, classes |
| GET | `/model` | all versions |

## Cloud / Audit

| Method | Path | Notes |
|-------|------|------|
| GET | `/cloud/status` | MQTT connection, queue depth, adapter status |
| GET | `/audit?patient_id=&action=&limit=&offset=` | audit log (admin only) |

## Export

| Method | Path | Notes |
|-------|------|------|
| GET | `/export/csv?patient_id=&hours=` | CSV download |

## Realtime (WebSocket/Socket.IO)

Events emitted by the backend: `vitals_update`, `alert`, `history_data`.
Client may emit `request_history` with `{hours, limit}`.
The frontend reconnects with exponential backoff (see `frontend/src/websocket.js`).

## Legacy aliases (deprecated)

`/api/health`, `/api/vitals/latest`, `/api/vitals/history`, `/api/vitals/stats`,
`/api/alerts`, `/api/export/csv`, `/api/model/info`, `/api/cloud/status`,
`/api/patient` (legacy single-patient). These map to v1 with `Deprecation`/`Sunset`
headers; migrate to `/api/v1/...`.

## OpenAPI

Swagger UI: `/api/docs` (when flask-smorest is installed). The raw spec is served
at `/api/docs/openapi.json`.