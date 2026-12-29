"""AI-HMS backend package (app factory + shared modules)."""

from __future__ import annotations

__all__ = ["__version__", "create_app"]

__version__ = "2.0.0"


def create_app(config_overrides: dict | None = None):
    """Create and configure the Flask application.

    Imported here so ``from backend.app import create_app`` works and so the
    factory lives in one place. The heavy lifting is in :mod:`backend.app.creator`.
    """
    from .creator import create_app as _create

    return _create(config_overrides)