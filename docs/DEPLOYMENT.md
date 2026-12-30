# Deployment

## Docker Compose (recommended for server)

Prerequisites: Docker + Docker Compose v2, and a `.env` with `JWT_SECRET_KEY` set.

```bash
cp .env.example .env
# edit .env: JWT_SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD, CORS_ORIGINS
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Services:
- `postgres` — system of record (volume `pgdata`)
- `redis` — cache/pubsub/offline queue (volume `redisdata`)
- `mosquitto` — MQTT broker (edge/cloud)
- `backend` — API/WS (stateless, replicas via `docker compose up --scale backend=3`)
- `frontend` — nginx serving the SPA
- `nginx` — reverse proxy / TLS termination (port 80; mount TLS configs for 443)

Smoke test:
```bash
curl http://localhost:8000/ready
curl http://localhost:8000/health
curl -k https://localhost/api/docs
```

## Bare metal (no Docker)

```bash
# system deps
sudo apt install python3.13-venv postgresql redis-server mosquitto

# database
sudo -u postgres createuser -P aihms
sudo -u postgres createdb -O aihms aihms

# app
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && edit .env   # set DATABASE_URL (postgresql+psycopg://...)
alembic -c alembic.ini upgrade head
python -m scripts.seed

# run
gunicorn -k gthread -w 2 -b 0.0.0.0:8000 wsgi:app
```

Serve the SPA with nginx (`docker/nginx.conf` is a good starting point, pointing
`/api/` and `/socket.io/` at the app and `/` at the `frontend/` static dir).

## Raspberry Pi (edge, lightweight)

The Pi does **not** run Postgres/Redis/MQTT-broker (unless you want a local broker).
It runs only the sensor process:

```bash
# on Pi
sudo python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt   # Pi-only hardware libs included by markers
export HARDWARE_MODE=hardware
export DATABASE_URL=sqlite:///./data/ai_hms.db   # local edge store
export CLOUD_ENABLED=true
export MQTT_BROKER=<server-ip>
export MQTT_TLS=true
python app.py   # legacy edge loop, or a new edge worker if/when added
```

Edge stores locally (SQLite) and publishes to MQTT for the server to ingest.
The Pi footprint stays small: no heavy server deps (Postgres drivers/Redis client
are optional/imports guarded).

## Scaling & operations

- Backend is stateless → scale replicas. Use Redis-backed rate limiting and a
  Socket.IO/Redis adapter when scaling realtime beyond one node.
- Migrations: `alembic -c alembic.ini upgrade head` (run once per deploy, not per replica).
- Backups: `pg_dump` for Postgres; Redis `BGSAVE`; Mosquitto persistence dir.
- Observability: `/metrics` (Prometheus), `/health` (liveness), `/ready` (readiness),
  JSON logs (structlog) → ship to your log pipeline.

## Troubleshooting

- **`/ready` 503** — Postgres unreachable: check `DATABASE_URL`, service health, network.
- **Auth 401 everywhere** — `JWT_SECRET_KEY` changed between restarts/requests, or
  token expired; log in again.
- **MQTT offline queue grows** — broker down or unreachable; check `mosquitto`, `last_error` in `/api/v1/cloud/status`.
- **Frontend stale** — clear browser cache; the SPA is static and served from nginx.
- **Migrations fail on prod** — ensure only one migration runs at a time (avoid
  running `upgrade head` concurrently from multiple replicas).