# Contributing to AI-HMS

Thanks for your interest! Please follow these guidelines to keep the codebase
clean, tested, and consistent.

## Development setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # set JWT_SECRET_KEY and DATABASE_URL
alembic -c alembic.ini upgrade head
python -m scripts.seed             # optional demo data
```

## Project layout

- `backend/app` — config, DB, models, auth/RBAC, security, app factory.
- `backend/routes` — versioned Flask blueprints (`/api/v1/...`).
- `backend/sensors`, `backend/ml`, `backend/alerts`, `backend/cloud` — domain packages.
- `frontend/` — vanilla-JS SPA (no build step).
- `tests/` — pytest suite (see `docs/TEST_PLAN.md`).

## Workflow

1. Create a branch: `feat/<scope>` or `fix/<scope>`.
2. Make changes; add/update tests. Keep `pytest` green.
3. Run quality gates locally:
   ```bash
   make lint      # ruff + mypy
   make test      # pytest
   make migrate   # alembic upgrade head (safe/idempotent on a dev DB)
   ```
4. Commit with clear messages (see below). Do **not** commit secrets.
5. Open a PR describing the change, testing, and any migration/behavior changes.

## Commit messages

Use conventional commits, one logical change per commit:
`feat(db): ...`, `feat(auth): ...`, `fix(sensors): ...`, `test(...): ...`,
`chore(ops): ...`, `docs: ...`. Reference issues when applicable.

## Code standards

- Python 3.11+, full type hints, `ruff` and `mypy` clean (`make lint`).
- No secrets in code; secrets from environment (`.env.example`).
- Keep REST/WS backward compatibility: prefer adding `/api/v1` routes; if you
  change legacy `/api/*` behavior, document it and keep the deprecation headers.
- New DB changes: add an Alembic migration; never edit applied migrations.
- New sensors/ML/alerts/cloud components: implement the existing interfaces
  (`BaseSensor`, model contract, rules/channels/adapters) and add tests with
  mocked hardware/external services.

## Testing

- `pytest` must pass. Add tests for new behavior (unit + integration as
  appropriate). See `docs/TEST_PLAN.md` for the plan and examples.
- Hardware/external services must be mocked/faked in CI (no real devices/brokers).

## Reporting issues

Include environment (OS, Python, DB, mode simulation/hardware), steps to
reproduce, expected vs actual, and logs/metrics where relevant. For security
issues, follow the disclosure guidance in `docs/SECURITY.md` (please report
privately rather than opening a public issue).

## Code of conduct

Be respectful and constructive. Harassment or abusive behavior is not tolerated.