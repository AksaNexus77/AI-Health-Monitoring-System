# Security

## Secrets & configuration
- All secrets come from environment variables (`JWT_SECRET_KEY`, DB passwords,
  SMTP, MQTT credentials). No secrets are committed; `.env.example` documents
  every variable with production guidance.
- Generate a strong JWT secret: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Use `.env` local-only; in Docker/K8s prefer secret managers over plain env.

## Authentication & authorization
- Passwords hashed with PBKDF2-SHA256 (werkzeug), configurable rounds (default 12).
- JWT access (short-lived, default 30 min) + refresh (default 7 days).
- Roles: `admin`, `doctor`, `nurse`, `viewer`; permission matrix in
  `backend/app/auth.py` (`ROLE_PERMISSIONS`).
- Per-patient scoping: non-admins must be assigned to a patient (`patient_assignments`)
  for writes; care-team roles may read within the current model. Enforce in
  `_ensure_assignment` (`backend/routes/patients.py`) and extend to vitals/alerts/
  export as you tighten scope.
- All writes and auth events are written to `audit_log` (actor, action, resource,
  patient, outcome, IP, user agent).

## Transport & headers
- Enforce TLS in production (nginx terminates/re-encrypts). Nginx sets
  `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `X-XSS-Protection`.
- CORS allowlist via `CORS_ORIGINS` (not `*` in production).

## Rate limiting & abuse
- Flask-Limiter (default `RATELIMIT_DEFAULT`); stricter limits on login (10/min).
- Use Redis storage when running multiple instances.

## Data protection
- Postgres: TLS in transit, encrypted volumes at rest where possible; restrict
  network access to the backend.
- Audit log is append-only (application-level; consider DB-level write restrictions).
- Sensitive data: minimize retention of raw ECG/device status per policy.

## MQTT / cloud
- Use TLS for MQTT (`MQTT_TLS=true`) and credentials; avoid anonymous in prod
  (set `allow_anonymous false` and per-device credentials).
- Validate/limit message sizes and rates at the broker.

## Dependencies & CI
- CI runs ruff + mypy + pytest + Docker build + Alembic check.
- Pin/scan dependencies (`pip-audit`, Dependabot) and keep images patched.

## Known hardening TODOs (see CHANGELOG for status)
- Strict patient-scoping for read across all endpoints (currently care-team read
  is allowed by design; tighten via assignments if required).
- Optional RS256/JWT rotation with a key ID (`kid`) for multi-issuer setups.