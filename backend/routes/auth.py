"""Authentication routes: login, refresh, logout, current user."""

from __future__ import annotations

import logging
from typing import Any

from flask import Blueprint, jsonify, request

from ..app import auth
from ..app.audit import audit_from_request
from ..app.config import get_config
from ..app.db import get_session
from ..app.models import User, utcnow

logger = logging.getLogger("AI-HMS.routes.auth")

bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def _access_minutes() -> int:
    return get_config().auth.access_token_minutes


def _body() -> dict[str, Any]:
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return {}
    return data


@bp.route("/login", methods=["POST"])
def login():
    """Exchange credentials for access + refresh tokens."""
    data = _body()
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": {"code": "validation_error", "message": "email and password are required.", "details": {}}}), 400

    # In-memory auth store (production: swap for SQLAlchemy User lookup).
    user = auth.authenticate(email, password)

    # Simple in-memory brute-force guard per email (production: Redis/Limiter).
    # Here we rely on Flask-Limiter on the endpoint (see app factory).

    if user is None:
        session = get_session()
        try:
            audit_from_request(
                session,
                action="auth.login_failed",
                resource_type="auth",
                outcome="failure",
                detail={"email": email},
            )
            session.commit()
        except Exception:  # pragma: no cover
            session.rollback()
        return jsonify({"error": {"code": "auth_invalid_credentials", "message": "Invalid email or password.", "details": {}}}), 401

    access = auth.create_access_token(user)
    refresh = auth.create_refresh_token(user)

    session = get_session()
    try:
        from sqlalchemy import update

        session.execute(update(User).where(User.email == email).values(last_login_at=utcnow()))
        audit_from_request(
            session,
            action="auth.login",
            resource_type="auth",
            user=user,
            detail={"role": user["role"]},
        )
        session.commit()
    except Exception:  # pragma: no cover
        session.rollback()

    return jsonify(
        {
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": _access_minutes(),
            "user": {
                "id": user["id"],
                "email": user["email"],
                "role": user["role"],
                "full_name": user["full_name"],
            },
        }
    )


def get_config_access_minutes() -> int:
    return __import__("..config", fromlist=["get_config"]).get_config().auth.access_token_minutes


@bp.route("/refresh", methods=["POST"])
def refresh():
    """Exchange a refresh token for a new access token."""
    data = _body()
    token = data.get("refresh_token") or ""
    if not token:
        return jsonify({"error": {"code": "validation_error", "message": "refresh_token is required.", "details": {}}}), 400
    try:
        payload = auth.decode_token(token, expected_type="refresh")
    except auth.AuthError as exc:
        return jsonify({"error": {"code": exc.code, "message": exc.message, "details": {}}}), 401
    except Exception:
        return jsonify({"error": {"code": "auth_invalid", "message": "Invalid refresh token.", "details": {}}}), 401

    user = auth.get_user_by_id(payload["sub"])
    if user is None or not user["is_active"]:
        return jsonify({"error": {"code": "auth_user_inactive", "message": "User inactive.", "details": {}}}), 401

    return jsonify(
        {
            "access_token": auth.create_access_token(user),
            "token_type": "Bearer",
            "expires_in": _access_minutes(),
        }
    )


@bp.route("/me", methods=["GET"])
def me():
    """Return the current authenticated user's profile."""
    from flask import g

    user = getattr(g, "current_user", None)
    if user is None:
        return jsonify({"error": {"code": "auth_required", "message": "Authentication required.", "details": {}}}), 401
    return jsonify({"user": user})


@bp.route("/logout", methods=["POST"])
def logout():
    """Client-side logout (tokens are stateless; audit the event)."""
    from flask import g
    from flask import request as req

    user = getattr(g, "current_user", None)
    if user is not None:
        session = get_session()
        try:
            audit_from_request(
                session,
                action="auth.logout",
                resource_type="auth",
                user=user,
                ip_address=req.remote_addr,
                user_agent=req.headers.get("User-Agent"),
            )
            session.commit()
        except Exception:  # pragma: no cover
            session.rollback()
    return jsonify({"success": True})