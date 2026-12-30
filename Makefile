# Make targets for AI-HMS.
#
# Requires: Python 3.11+, Docker (for up/down), pipx or local venv for ruff/mypy.
#
# Usage:
#   make dev      # run backend locally with simulation data (needs deps installed)
#   make test     # run pytest
#   make lint     # ruff + mypy
#   make migrate  # alembic upgrade head (uses DATABASE_URL or default SQLite)
#   make seed     # create demo users/patient and register an initial model
#   make train    # train a model from synthetic data and register it
#   make up       # docker compose up --build (full stack, simulation mode)
#   make down     # docker compose down

PY ?= python
DOCKER_COMPOSE ?= docker compose
VENV ?= .venv
BIN := $(VENV)/Scripts/python.exe
ifeq ($(OS),Windows_NT)
  BIN := $(VENV)/Scripts/python.exe
  COMPOSE := docker compose
else
  BIN := $(VENV)/bin/python
  COMPOSE := docker compose
endif

.PHONY: help dev test lint migrate seed train up down logs reset-db build

help:
	@echo "AI-HMS targets:"
	@echo "  dev       Run backend locally (simulation mode)"
	@echo "  test      Run pytest"
	@echo "  lint         Run ruff + mypy"
	@echo "  migrate     Run Alembic upgrade head"
	@echo "  seed        Seed demo data (users/patient/model)"
	@echo "  train       Train + register a model (synthetic)"
	@echo "  up          Build and run the full Docker stack"
	@echo "  down        Stop and remove containers"
	@echo "  logs        Tail backend logs"
	@echo "  reset-db    Delete local SQLite DB (destructive)"

dev:
	$(BIN) -m uvicorn wsgi:app --reload --host 0.0.0.0 --port 8000

test:
	$(BIN) -m pytest -q

lint:
	python -m ruff check backend tests train_model.py
	python -m ruff format --check backend tests train_model.py || true
	python -m mypy backend

migrate:
	$(BIN) -m alembic -c alembic.ini upgrade head

migrate-down:
	$(BIN) -m alembic -c alembic.ini downgrade -1

seed:
	$(BIN) scripts/seed.py

train:
	$(BIN) train_model.py --eval

up:
	$(COMPOSE) up --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f backend

build:
	$(COMPOSE) build

reset-db:
	rm -f data/ai_hms.db data/test.db 2>/dev/null || true