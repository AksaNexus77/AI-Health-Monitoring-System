"""Shared request helpers: current user (from JWT), pagination, error shapes."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import Flask, g, jsonify, request

from . import auth


def get_current_user() -> dict[str, Any] | None:
    """Return the authenticated user from the bearer token, else ``None``."""
    user = getattr(g, "current_user", None)
    if user is not None:
        return user
    try:
        user = auth.authenticate_request(request.headers.get("Authorization"))
        g.current_user = user
        return user
    except auth.AuthError:
        return None


def require_user() -> dict[str, Any]:
    """Return the current user or raise an AuthError-equivalent response."""
    user = get_current_user()
    if user is None:
        raise AuthRequired()
    return user


class AuthRequired(Exception):
    def __init__(self) -> None:
        super().__init__("Authentication required.")


def json_error(code: str, message: str, status: int = 400, details: Any = None):
    return jsonify({"error": {"code": code, "message": message, "details": details or {}}}), status


def paginate_args(default_limit: int = 50, max_limit: int = 200) -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", default_limit))
    except (TypeError, ValueError):
        limit = default_limit
    try:
        offset = int(request.args.get("offset", 0))
    except (TypeError, ValueError):
        offset = 0
    limit = max(1, min(limit, max_limit))
    offset = max(0, offset)
    return limit, offset


def require_permission(permission: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator ensuring the current user holds ``permission``."""

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = get_current_user()
            if user is None:
                return json_error("auth_required", "Authentication required.", 401)
            if not auth.has_permission(user, permission):
                return json_error("forbidden", "Insufficient permission.", 403)
            kwargs["user"] = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def init_app(app: Flask) -> None:
    """Load the JWT on every request and expose ``g.current_user``.

    Also binds a request-scoped DB session (see db.get_session) so a request
    uses a single session, avoiding cross-session identity-map issues.
    """
    from . import db as _db

    @app.before_request
    def _open_session() -> None:
        _db.bind_request_session(_db.get_session_factory()())

    @app.teardown_request
    def _close_session(exc) -> None:  # noqa: ANN001
        _db.pop_request_session()

    @app.before_request
    def _load_user() -> None:
        # Skip auth for public health/docs endpoints and preflight.
        if request.method == "OPTIONS":
            return None
        path = request.path
        public = (
            path.startswith("/api/v1/auth/login")
            or path.startswith("/api/v1/auth/refresh")
            or path.startswith("/health")
            or path.startswith("/ready")
            or path.startswith("/live")
            or path.startswith("/metrics")
            or path.startswith("/api/docs")
            or path == "/"
        )
        if public:
            g.current_user = None
            return None
        try:
            g.current_user = auth.authenticate_request(request.headers.get("Authorization"))
        except auth.AuthError:
            g.current_user = None
        return None