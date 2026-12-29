"""SQLAlchemy engine / session management with SQLite and Postgres support.

The engine is created lazily from :class:`~app.config.DatabaseConfig`. SQLite
falls back gracefully: file-based SQLite is used by default, and Postgres is used
whenever ``DATABASE_URL`` points at a ``postgresql://`` URL.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import DatabaseConfig, get_config

_lock = threading.Lock()
_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker] = None


def _apply_sqlite_pragmas(engine: Engine) -> None:
    """Enable foreign keys + WAL for SQLite (ignored on other dialects)."""

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection, connection_record):  # pragma: no cover
        # Only SQLite connections reach this listener.
        try:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
        except Exception:  # pragma: no cover - non-SQLite driver
            pass


def init_engine(config: Optional[DatabaseConfig] = None) -> Engine:
    """Create (once) and return the SQLAlchemy engine."""
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            return _engine
        cfg = config or get_config().database
        if cfg.is_sqlite:
            # File SQLite keeps data across processes; use StaticPool only for
            # in-memory SQLite used by tests.
            if ":memory:" in cfg.url or cfg.url.endswith("mode=memory"):
                engine = create_engine(
                    cfg.url,
                    connect_args={"check_same_thread": False},
                    poolclass=StaticPool,
                    echo=cfg.echo,
                )
            else:
                engine = create_engine(
                    cfg.url,
                    pool_pre_ping=True,
                    echo=cfg.echo,
                )
            _apply_sqlite_pragmas(engine)
        else:
            engine = create_engine(
                cfg.url,
                pool_pre_ping=True,
                pool_size=cfg.pool_size,
                max_overflow=cfg.max_overflow,
                echo=cfg.echo,
                future=True,
            )
        _engine = engine
        _session_factory = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False
        )
        return engine


def get_engine() -> Engine:
    if _engine is None:
        return init_engine()
    return _engine


def get_session_factory() -> sessionmaker:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


def get_session() -> Session:
    """Return a new ORM session (caller owns closing/committing)."""
    return get_session_factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional session scope: commit on success, rollback on error."""
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine() -> None:
    """Drop the cached engine/factory (useful for tests)."""
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None