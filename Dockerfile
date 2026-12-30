# syntax=docker/dockerfile:1
# AI-HMS backend image (runs with Postgres/Redis in the compose network).
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

# OS deps for psycopg/redis builds (psycopg has manylinux wheels; slim image is fine).
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first for layer caching.
COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

# Application code.
COPY backend ./backend
COPY alembic.ini ./alembic.ini
COPY backend/alembic ./backend/alembic
COPY wsgi.py ./wsgi.py
COPY .env.example ./.env.example

# Non-root runtime user.
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Default to gunicorn with the app factory. Use 1 worker per container and scale
# horizontally via compose replicas (stateless app + shared Postgres/Redis).
CMD ["sh", "-c", "alembic -c alembic.ini upgrade head && gunicorn -k gthread -w 1 -b 0.0.0.0:8000 --threads 8 wsgi:app"]