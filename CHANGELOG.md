# Changelog

All notable changes to AI-HMS are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[Semantic Versioning](https://semver.org/).

## [2.0.0] — 2026-12-30

### Added
- Multi-patient architecture (Postgres + SQLAlchemy + Alembic, SQLite fallback via
  `DATABASE_URL`) with full schema (`users`, `patients`, `patient_assignments`,
  `monitoring_sessions`, `vitals_readings`, `alert_rules`, `alerts`,
  `silence_windows`, `audit_log`, `model_versions`, `cloud_sync_status`).
- JWT auth (access+refresh) with roles `admin/doctor/nurse/viewer`, RBAC
  permissions, per-patient assignment scoping, and audit log on writes.
- Versioned API under `/api/v1` with backward-compatible `/api` aliases and
  `Deprecation`/`Sunset` headers; consistent error shape; pagination; marshmallow/
  flask-smorest validation; OpenAPI docs at `/api/docs`.
- Pluggable sensor drivers: `BaseSensor`, MAX30100, MAX30102, AD8232, DS18B20,
  Simulation; health checks, reconnect, calibration, and signal-quality filtering
  (moving average + outlier rejection) with per-sensor quality scores.
- ML: versioned registry (metadata/metrics/feature schema/classes/drift baseline),
  XGBoost model with rule-based fallback, SHAP top-3 explanations, confidence,
  and feature-drift checks (z-score/PSI). 12 features / 3 classes preserved.
- Alert engine: DB-driven rules, dedup/cooldown, escalation (Warning→Critical),
  ack workflow with audit, multi-channel notifications (WebSocket/email/webhook/
  MQTT), and silence windows.
- Cloud sync: resilient MQTT (QoS 1, TLS), Redis offline queue + replay, optional
  AWS IoT Core and HTTP webhook adapters, `/api/v1/cloud/status`.
- Frontend SPA (`frontend/`): login, patient selector, role-aware UI, live vitals
  cards, real-time ECG with lead-off, trends + time range, alerts with ack/silence,
  SHAP panel, sensor quality, CSV export, WS reconnect with exponential backoff,
  dark medical theme, responsive + WCAG AA-conscious.
- Ops: Docker Compose (postgres, redis, mosquitto, backend, nginx, frontend),
  root Dockerfile, gunicorn WSGI entrypoint, structlog JSON logging,
  Prometheus `/metrics`, `/health`, `/ready`, `/live`, Makefile, and GitHub Actions
  CI (ruff, mypy, pytest, Docker build, Alembic check).
- Seed script, training script (synthetic/CSV/retrain-from-DB), and docs set
  (ARCHITECTURE, API, DEPLOYMENT, SECURITY, ML_PIPELINE, HARDWARE,
  MIGRATION_SQLITE_TO_POSTGRES, TEST_PLAN).

### Changed
- Root `app.py`/monolithic modules superseded by `backend/` package; legacy
  single-patient path remains available for the Pi edge flow.
- Alerting moved from a hardcoded module list to DB-driven rules.

### Notes
- Hardware-only drivers return "disconnected/quality 0" gracefully when libs or
  devices are absent, so `docker compose up` runs in simulation mode with zero
  hardware.
- See `docs/MIGRATION_SQLITE_TO_POSTGRES.md` for the data migration procedure.

## [1.x] — legacy

Original single-patient Raspberry Pi + Flask + SQLite + MQTT implementation
(`app.py`, `sensor_manager.py`, `ml_model.py`, `alert_manager.py`, `data_logger`).
Preserved for edge compatibility; superseded by v2 server architecture.