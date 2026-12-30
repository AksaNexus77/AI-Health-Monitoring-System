# SQLite → Postgres Migration Guide

AI-HMS supports SQLite (default for local/dev/Pi) and PostgreSQL (recommended for
server deployments). Switching is a configuration change plus a one-time data
copy; the Alembic schema is dialect-agnostic.

## 1. Pre-flight
- Choose `DATABASE_URL`:
  - SQLite: `sqlite:///./data/ai_hms.db` (default)
  - Postgres: `postgresql+psycopg://USER:PASSWORD@HOST:5432/DB`
- Back up the existing SQLite file (`cp data/ai_hms.db data/ai_hms.db.bak`).
- Ensure Postgres is running and the DB/user exist.

## 2. Schema creation (fresh Postgres)
```bash
export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:5432/DB"
alembic -c alembic.ini upgrade head
```
This applies the initial migration (and any future ones) to Postgres.

## 3. Copy data from SQLite to Postgres
Two options:

### A. Using SQLAlchemy (recommended, dialect-safe)
```python
# scripts/migrate_sqlite_to_pg.py
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# point config at the target; use a helper to bind both engines
from backend.app.config import get_config
from backend.app.db import reset_engine, init_engine, get_engine
from backend.app import models

sqlite_url = "sqlite:///./data/ai_hms.db"
pg_url = os.environ["DATABASE_URL"]

src = create_engine(sqlite_url)
dst = create_engine(pg_url)

# create schema on target
models.Base.metadata.create_all(dst)

src_tables = set(models.Base.metadata.tables.keys())
dst = Session(bind=dst)
with Session(bind=src) as src_sess:
    # Create in dependency order (simple FK-safe order)
    order = [
        "users", "patients", "patient_assignments", "monitoring_sessions",
        "vitals_readings", "alert_rules", "alerts", "silence_windows",
        "audit_log", "model_versions", "cloud_sync_status",
    ]
    for name in order:
        if name not in src_tables:
            continue
        rows = src_sess.execute(models.Base.metadata.tables[name].select()).all()
        if not rows:
            continue
        # Convert Row objects to dicts and insert; JSON/DateTime handled by types.
        dicts = [dict(r._mapping) for r in rows]
        dst.execute(models.Base.metadata.tables[name].insert(), dicts)
    dst.commit()
print("migration complete")
```
> Caveats: reset any DB sequences/identity columns if using SERIAL; the schema
> uses UUID/text PKs (no sequences), so copy is straightforward. JSON columns
> are copied as JSON values; datetimes are naive-UTC and preserved.

### B. Generic dump/restore (if only schema+data via tool)
SQLite doesn't natively export to Postgres; prefer Option A or a converter
(e.g., `pgloader` with an sqlite source). If using pgloader:
```bash
pgloader sqlite:///./data/ai_hms.db postgresql://USER:PASSWORD@HOST:5432/DB
```

## 4. Switch the app to Postgres
```bash
export DATABASE_URL="postgresql+psycopg://USER:PASSWORD@HOST:5432/DB"
# restart app/replicas; verify /ready returns 200
curl http://localhost:8000/ready
```
- Ensure `psycopg[binary]` is installed (in requirements).
- Redis remains Redis; no migration needed.

## 5. Postgres-specific considerations
- **Types**: JSON → `jsonb` is preferable for querying; the current schema uses
  `JSON`. For advanced query workloads, migrate JSON columns to `jsonb` in a
  follow-up migration and add indexes (e.g., GIN) where needed.
- **Concurrency**: Postgres handles higher concurrency; SQLite was fine for the
  Pi/edge single-writer model. Set `SQLALCHEMY_POOL_SIZE` per replica.
- **Timezones**: schema stores naive UTC (portable). If you need tz-aware
  timestamps, add a migration to use `DateTime(timezone=True)` and backfill.
- **Constraints**: FK `ON DELETE CASCADE` behaviors are preserved; verify
  `alembic check` reports no pending diffs.
- **Performance**: add indexes for common queries (already present:
  `vitals_patient_timestamp`, `alerts_patient_fired`, etc.).

## 6. Verification checklist
- [ ] `alembic upgrade head` succeeds on Postgres.
- [ ] `alembic check` (or `alembic current` == `head`) clean.
- [ ] Row counts match source per table.
- [ ] App `/ready` 200; `/api/v1/patients` returns seeded data.
- [ ] Alerting/ML smoke: create a reading, confirm rule fires and model predicts.
- [ ] Keep the SQLite backup until validated.

## 7. Rollback
- Keep the SQLite backup; set `DATABASE_URL` back to SQLite and restart.
- For Postgres, restore from a `pg_dump` taken before the cutover if needed.

See `docs/DEPLOYMENT.md` and `docs/ARCHITECTURE.md` for run/ops context.