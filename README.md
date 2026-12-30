# AI-HMS · AI Health Monitoring System

> Real-time multi-patient vital signs monitoring with edge AI, IoT cloud sync,
> an authenticated web dashboard, and a production-ready server architecture.

**Current version:** 2.0.0 (backend refactor + Postgres/Redis/MQTT + JWT/RBAC +
versioned model registry). Legacy single-patient code remains importable via the
root modules for the Raspberry Pi edge path.

---

## Why this exists

AI-HMS continuously collects vital signs (heart rate, SpO₂, temperature, ECG,
respiration, blood pressure), runs a risk-classification model, raises alerts,
and streams everything to a live dashboard — with audit, RBAC, alerting rules,
and resilient cloud sync.

---

## Architecture at a glance

```
   Raspberry Pi (optional edge)                Server (Docker)
   ─────────────────────────                   ─────────────────────────────
   sensors → filtering → MQTT ──┐         ┌──► nginx (TLS/routing) ──► frontend SPA
                               │         │              │
                               │         │        ┌─────┴──────┐
                               │         │        │ backend   │  (stateless, /api/v1)
                               │         │        │ REST+WS   │
                               │         │        └──┬─────┬───┘
                               │         │        │     │
                               │      Redis (cache/queue)  Postgres (data)
                               │         │
                               └─────────┴──► Mosquitto (MQTT broker) ──► AWS IoT / webhook
```

- **Backend**: Flask + Flask-SocketIO, SQLAlchemy + Alembic, JWT auth + RBAC,
  versioned model registry (XGBoost / rule-based), DB-driven alert engine with
  cooldown/escalation/silences, cloud sync (MQTT + Redis offline queue + adapters).
- **Postgres**: system of record (patients, sessions, vitals, alerts, rules,
  audit, model registry). **SQLite** fallback via `DATABASE_URL`.
- **Redis**: cache, pub/sub (realtime fan-out), cloud offline queue.
- **Mosquitto**: MQTT broker for edge/cloud.
- **Frontend**: vanilla-JS SPA (`frontend/`) — login, patient selector, vitals
  cards, real-time ECG with lead-off, trends + range picker, alerts (ack/silence),
  SHAP panel, sensor quality, CSV export, WS reconnect with backoff.
  *Trade-off note:* vanilla JS (no build step) keeps the Pi/static story simple
  and avoids a Node toolchain; component ergonomics are handled by a small module
  pattern. A Vite+React build would be more ergonomic at the cost of a build
  pipeline and heavier static output.

For the full diagram and component details see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Project structure

```
ai-hms/
├── backend/
│   ├── app/            # config, db, models, auth, rbac, security, audit,
│   │                  # creator (app factory), openapi, logging/metrics/health
│   ├── routes/         # v1 blueprints: auth, patients, sessions, vitals,
│   │                  # alerts (+rules/silence), export, model, cloud, audit
│   ├── sensors/        # BaseSensor + MAX30100/102, AD8232, DS18B20, Simulation
│   ├── ml/             # features, model, registry, explain (SHAP), drift
│   ├── alerts/         # engine, channels, escalation, silence
│   ├── cloud/          # MQTT publisher + Redis queue + AWS IoT/webhook adapters
│   ├── alembic/        # migrations (0001_initial)
│   └── ...
├── frontend/           # SPA: index.html, styles.css, src/*.js
├── app_streamlit.py    # read-only Streamlit viewer (http://localhost:8501)
├── tests/              # pytest suite (API, sensors, ML, alerts, cloud, coverage)
├── scripts/seed.py     # demo data
├── train_model.py      # training (synthetic/CSV/DB) + registration
├── wsgi.py             # WSGI entrypoint (gunicorn/waitress)
├── alembic.ini, Dockerfile, docker-compose.yml, Makefile
├── docs/               # ARCHITECTURE, API, DEPLOYMENT, SECURITY, ML_PIPELINE,
│                       # HARDWARE, MIGRATION_SQLITE_TO_POSTGRES, TEST_PLAN
├── .github/workflows/ci.yml
├── .env.example
├── requirements.txt
└── README.md
```

Legacy root modules (`app.py`, `sensor_manager.py`, `ml_model.py`,
`alert_manager.py`, `train_model.py` older logic) remain runnable for the original
single-patient edge flow; the new code lives under `backend/`.

---

## Quick start (Docker — simulation mode, zero hardware)

```bash
git clone <repo> && cd ai-hms
cp .env.example .env
# generate a real secret and set it in .env:
#   python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build -d
docker compose ps
```

- API: http://localhost:8000 (health `/health`, readiness `/ready`, metrics `/metrics`)
- Docs: http://localhost:8000/api/docs
- UI: http://localhost:8080 (nginx → frontend SPA; nginx on :80 too)
- Seed demo data (after migrations):
  ```bash
  docker compose exec backend python -m scripts.seed
  ```
  Log in as `admin@ai-hms.local` / `adminpass123` (change immediately in prod).

## Quick start (local, without Docker)

```bash
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env

# migrate (SQLite default)
alembic -c alembic.ini upgrade head
python -m scripts.seed

# run API + serve the SPA from the app
#   Note: gunicorn is Unix-only (fcntl). On Windows use waitress instead:
#       waitress-serve --listen=0.0.0.0:8000 wsgi:app
#   (or: python -c "from waitress import serve; from wsgi import app; serve(app, host='0.0.0.0', port=8000)")
# Streamlit dashboard (read-only viewer): 
#       streamlit run app_streamlit.py   # -> http://localhost:8501
```

### Two dashboards (pick one)

- **Interactive SPA (recommended):** Flask serves `frontend/` — login, patient
  selector, live vitals cards, real-time ECG with lead-off, HR/SpO₂/temp trends,
  alerts with ack/silence, SHAP explanations, sensor quality, CSV export, dark
  medical theme.
  - Local (backend on :8000): http://localhost:8000
  - Docker: http://localhost:8080 (nginx) or :80
  - Login: `admin@ai-hms.local` / `adminpass123` (from `scripts.seed`)
- **Streamlit viewer (read-only):** `streamlit run app_streamlit.py`
  - http://localhost:8501
  - Reads the SQLite store directly (v2 schema, falls back to legacy); no login,
    good for quick inspection/reading.

Both read the same data (the backend writes `data/ai_hms.db`; the Streamlit app
reads it directly). Streamlit needs `streamlit`+`pandas` installed.

Raspberry Pi edge (legacy): set `HARDWARE_MODE=hardware`, a local SQLite
`DATABASE_URL`, and optionally `CLOUD_ENABLED=true` to publish over MQTT. See
[`docs/HARDWARE.md`](docs/HARDWARE.md) and [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

---

## Authentication & roles

- Login: `POST /api/v1/auth/login` → `{access_token, refresh_token, ...}`.
- Send `Authorization: Bearer <access_token>` on authenticated requests.
- Roles: `admin`, `doctor`, `nurse`, `viewer` (permission matrix in
  `backend/app/auth.py`).
- Per-patient scoping: non-admins need a `patient_assignment` for writes; care
  team roles have read access under the current model. All writes are audited.
- Refresh: `POST /api/v1/auth/refresh`; logout: `POST /api/v1/auth/logout`.

See [`docs/SECURITY.md`](docs/SECURITY.md).

---

## API v1 (high level)

Full reference: [`docs/API.md`](docs/API.md).

- Versioned: `/api/v1/...`. Legacy `/api/...` aliases still work (deprecated,
  return `Deprecation`/`Sunset` headers).
- List endpoints paginate (`limit`, `offset`) and include `count`/`total`.
- Errors: `{ "error": { "code", "message", "details" } }`.
- Validation via marshmallow/flask-smorest; OpenAPI/Swagger at `/api/docs`.

Key resources: patients, vitals (latest/history/stats/record), alerts
(list/ack/dismiss/evaluate), alert rules, silences, model info, cloud status,
audit, CSV export.

---

## ML

- **12 features**, **3 classes** (normal/warning/critical) — see
  [`docs/ML_PIPELINE.md`](docs/ML_PIPELINE.md) and `backend/ml/features.py`.
- Versioned registry (`model_versions`); `/api/v1/model/info` returns
  version/metrics/train-date/feature-schema.
- Training: `python train_model.py --eval` (synthetic), `--data file.csv`, or
  `--retrain-from-db`.
- SHAP top-3 explanations + confidence in inference payloads; feature-drift
  checks (z-score/PSI).
- Fallback to a rule-based model when no artifact is available.

---

## Alerting

- DB-driven rules (`metric`, `operator`, `threshold`, `severity`,
  `cooldown_seconds`, `channels`, optional `escalate_after_minutes`).
- Dedup/cooldown, escalation Warning→Critical after N minutes (with audit),
  acknowledge workflow (audit), and silence windows for maintenance.
- Channels: WebSocket, email, webhook, MQTT (`backend/alerts/channels.py`).

---

## Cloud sync

- Resilient MQTT (QoS 1, optional TLS), per-patient topics, offline queue in
  Redis, replay on reconnect.
- Optional AWS IoT Core and generic HTTP webhook adapters.
- Status: `GET /api/v1/cloud/status`.
See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

---

## Testing & quality

```bash
make test     # pytest (73 tests, ~80% coverage on backend core)
make lint     # ruff + mypy
```

- Sensors mocked hardware (MAX30100/102, AD8232, DS18B20) + simulation.
- ML pipeline, alert rules (cooldown/escalation/silence/channels), API
  integration (auth/RBAC/CRUD/audit), cloud publish/queue/adapters.
- CI (`.github/workflows/ci.yml`): ruff, mypy, pytest, Docker build, Alembic check.
See [`docs/TEST_PLAN.md`](docs/TEST_PLAN.md).

---

## Configuration

See [`.env.example`](.env.example) for the full documented list (database,
Redis, JWT, sensors, alerts, channels, MQTT/AWS). Key variables:
`DATABASE_URL` (SQLite vs Postgres), `REDIS_URL`, `JWT_SECRET_KEY`
(required in prod), `HARDWARE_MODE`, `SAMPLING_INTERVAL`, `CLOUD_ENABLED`,
`MQTT_*`, `ALERT_*`, `CORS_ORIGINS`, `RATELIMIT_DEFAULT`.

---

## Deployment

- **Docker Compose**: `postgres`, `redis`, `mosquitto`, `backend`,
  `frontend` (nginx serves the SPA), `nginx` (proxy/TLS).
- **Bare metal**: gunicorn + Postgres/Redis/Mosquitto services; nginx for TLS/static.
- **Pi edge**: lightweight sensor process with local SQLite + optional MQTT; the
  Pi does not run Postgres/Redis/MQTT-broker (server runs those in Docker).

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
**SQLite → Postgres migration guide:** [`docs/MIGRATION_SQLITE_TO_POSTGRES.md`](docs/MIGRATION_SQLITE_TO_POSTGRES.md).

---

## Use cases

Remote patient monitoring; chronic/COVID-19 SpO₂ & temperature tracking;
ambulance/remote handoff; post-operative care; early-warning to reduce visits.

---

## License

MIT. See `LICENSE` (if present) for details.