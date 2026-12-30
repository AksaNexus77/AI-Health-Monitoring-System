# AI-HMS Architecture

> Current architecture (v2) with Postgres, Redis, MQTT and a stateless backend.
> See the original edge-only design in the legacy root modules (`app.py`,
> `sensor_manager.py`, etc.) which remain importable for the Raspberry Pi path.

---

## 1. System diagram

```
                         ┌──────────────────────────────┐
        Raspberry Pi     │  Edge (optional)             │
        ─────────────    │  sensors → filtering → MQTT  │
        ┌───────┐        │  (pluggable drivers)        │
        │MAX3010│──I2C───┤                              │
        │MAX3010│        │                              │
        │AD8232 │──SPI───┤                              │
        │DS18B20│─1Wire──┤                              │
        └───┬───┘        └──────────────┬───────────────┘
            │ LAN/Wi-Fi                 │ MQTT (QoS1/TLS)
            ▼                           ▼
    ┌────────────────────────────────────────────────────────┐
    │                Backend (stateless, horizontally scalable)│
    │  ┌────────────┐  ┌──────────────┐  ┌────────────────┐ │
    │  │ Flask API  │  │ Auth/JWT     │  │ ML inference│ │
    │  │ /api/v1    │  │ + RBAC/audit │  │ XGBoost/rule│ │
    │  └─────┬──────┘  └──────┬───────┘  └───────┬────────┘ │
    │        │ SQLAlchemy     │ Redis pub/sub    │          │
    └────────┼───────────────┼──────────────────┼──────────┘
             │               │                  │
    ┌────────▼────┐   ┌──────▼──────┐   ┌───────▼────────┐
    │  Postgres   │   │    Redis    │   │    Mosquitto   │
    │ (patients,  │   │ cache/pubsub│   │ MQTT broker     │
    │  vitals,    │   │ offline q   │   │ (cloud/edge)    │
    │  alerts,..) │   │             │   │                 │
    └─────────────┘   └─────────────┘   └───────┬────────┘
                                               │
                                   ┌───────────▼────────────┐
                                   │ AWS IoT / HTTP webhook │
                                   └────────────────────────┘

    Browser (SPA) ──HTTPS──► Nginx ──► backend :8000 (REST + WS)
```

## 2. Components

| Component | Responsibility |
|-----------|----------------|
| Backend (`backend/`) | REST/WebSocket under `/api/v1`, auth/RBAC, ML inference, alert engine, cloud sync. Stateless — any instance can handle any request. |
| Postgres | System of record: users, patients, sessions, vitals, alert rules/alerts, audit log, model registry, silences. |
| Redis | Cache, pub/sub for realtime fan-out, cloud offline queue (Redis lists). |
| Mosquitto | MQTT broker for edge/cloud (QoS 1, optional TLS). |
| Nginx | TLS termination, routing `/api/*` and `/socket.io/*` to backend, static SPA. |
| Frontend (`frontend/`) | Vanilla-JS SPA: login, patient selector, vitals cards, ECG, trends, alerts, SHAP, quality, CSV export. |

## 3. Data model (multi-patient)

```
users ──< patient_assignments >── patients ──< monitoring_sessions
                                                             │
                                                             └──< vitals_readings
patients ──< alerts >── alert_rules
patients ──< silence_windows
users ──< audit_log  (append-only; actor/resource/patient)
model_versions (versioned, one active)
cloud_sync_status (singleton snapshot)
```

Key invariants:
- Every vitals/alert/export is scoped by `patient_id`; RBAC determines who may access it (`admin`/`superuser` bypass; others via assignments or care-team read).
- All writes write an `audit_log` row.
- `model_versions.is_active` is single-true (enforced by the registry service, not a DB partial index for portability).

## 4. Statelessness & horizontal scaling

- The backend holds no local session state: JWT is self-contained; the DB/Redis are shared.
- `gunicorn -k gthread` or multiple containers/replicas behind nginx.
- Realtime: Socket.IO sticky sessions or a Redis adapter when scaling beyond one node.
- Rate limiting: Flask-Limiter with Redis storage in multi-instance deployments.

## 5. Reliability

- MQTT offline queue in Redis → replay on reconnect (QoS 1, at-least-once; clients dedupe by message id where needed).
- Alert dedup/cooldown prevents storms; escalation after N minutes; silences for maintenance.
- `/health` liveness, `/ready` readiness (DB reachable), `/live` liveness, `/metrics` Prometheus.

## 6. Security

- JWT (HS256; RS256 recommended at scale) with role + optional patient scope.
- Passwords PBKDF2-SHA256 (werkzeug).
- Security headers via nginx; CORS allowlist; rate limiting; secrets from env only.
- Audit log for all writes and auth events. See `docs/SECURITY.md`.

## 7. Deployment shapes

- **Server (Docker Compose):** postgres + redis + mosquitto + backend + nginx + frontend. `docker compose up`.
- **Bare metal:** run backend via gunicorn/uWSGI behind nginx; Postgres/Redis as services.
- **Pi (edge):** lightweight Python process with `HARDWARE_MODE=hardware`; only sensors + optional MQTT publish. The Pi does **not** run Postgres/Redis.

See `docs/DEPLOYMENT.md` and `docs/ARCHITECTURE.md` migration notes for SQLite→Postgres.