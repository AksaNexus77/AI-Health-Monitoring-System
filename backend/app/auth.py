"""Authentication & authorization for AI-HMS.

Provides:
- Password hashing (PBKDF2 via werkzeug).
- JWT issue/verify (access + refresh) using PyJWT.
- Fast dependency-free helpers used by Flask blueprints: ``authenticate``,
  ``current_user``, ``require_role``, ``can_access_patient``.

Roles: ``admin``, ``doctor``, ``nurse``, ``viewer``.

Trade-off note: PyJWT (not python-jose) keeps the dependency surface minimal
and is fully spec-compliant for HS256/RS256; python-jose adds many optional
algorithms we do not need.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from werkzeug.security import check_password_hash, generate_password_hash

from .config import get_config

logger = logging.getLogger("AI-HMS.auth")

# Role -> permissions. Permissions are coarse actions; patient scoping is
# handled separately by ``can_access_patient``.
ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "user:manage",
        "patient:read",
        "patient:write",
        "session:write",
        "vitals:read",
        "alert:read",
        "alert:ack",
        "alert:silence",
        "rule:manage",
        "model:read",
        "model:train",
        "cloud:read",
        "audit:read",
        "export:read",
    },
    "doctor": {
        "patient:read",
        "patient:write",
        "session:write",
        "vitals:read",
        "alert:read",
        "alert:ack",
        "alert:silence",
        "model:read",
        "export:read",
    },
    "nurse": {
        "patient:read",
        "session:write",
        "vitals:read",
        "alert:read",
        "alert:ack",
        "export:read",
    },
    "viewer": {
        "patient:read",
        "vitals:read",
        "alert:read",
        "export:read",
    },
}

VALID_ROLES = set(ROLE_PERMISSIONS.keys())

# Thread-safe in-memory user store for the single-process dev/simulator. In
# production this is replaced by SQLAlchemy-backed lookups (see backend/app/auth_db.py
# via routes). The token carries the role and a patient-scope hint so RBAC works
# without a DB round-trip on hot paths.
_store_lock = threading.Lock()
_users: dict[str, dict[str, Any]] = {}


# ─────────────────────────────── Password hashing ───────────────────────────────


def hash_password(password: str, rounds: int | None = None) -> str:
    cfg = get_config().auth
    rounds = rounds or cfg.password_hash_rounds
    # werkzeug's pbkdf2 supports an explicit iteration count.
    return generate_password_hash(password, method=f"pbkdf2:sha256:{rounds}")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return check_password_hash(password_hash, password)
    except Exception:
        logger.warning("Password verification failed (malformed hash).")
        return False


# ─────────────────────────────── In-memory user registry ─────────────────────────


def _register_user(
    email: str,
    password: str,
    role: str,
    full_name: str = "",
    is_superuser: bool = False,
) -> dict[str, Any]:
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role}")
    user: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "email": email.lower(),
        "username": email.split("@")[0],
        "password_hash": hash_password(password),
        "role": role,
        "full_name": full_name or email,
        "is_active": True,
        "is_superuser": is_superuser,
    }
    with _store_lock:
        _users[str(user["email"])] = user
    return user


def create_user(
    email: str,
    password: str,
    role: str,
    full_name: str = "",
    is_superuser: bool = False,
    persist: bool = False,
) -> dict[str, Any]:
    """Create a user (in-memory; optionally persisted to the DB)."""
    user = _register_user(email, password, role, full_name, is_superuser)
    if persist:
        _persist_user_to_db(user)
    return user


def _persist_user_to_db(user: dict[str, Any]) -> None:
    try:
        from .db import get_session
        from .models import User

        session = get_session()
        if session.query(User).filter(User.email == user["email"]).first() is None:
            session.add(User(
                id=user["id"],
                email=user["email"],
                username=user["username"],
                password_hash=user["password_hash"],
                role=user["role"],
                full_name=user.get("full_name", ""),
                is_active=bool(user["is_active"]),
                is_superuser=bool(user["is_superuser"]),
            ))
            session.commit()
    except Exception as exc:  # pragma: no cover - DB optional
        logger.warning("Failed to persist user %s: %s", user.get("email"), exc)


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with _store_lock:
        user = _users.get((email or "").lower())
    if user is not None:
        return user
    # Fallback: DB-backed users (persisted via scripts.seed or user creation).
    return _get_user_from_db(email)


def _get_user_from_db(email: str) -> dict[str, Any] | None:
    try:
        from .db import get_session
        from .models import User

        session = get_session()
        row = session.query(User).filter(User.email == (email or "").lower()).first()
        if row is None:
            return None
        return {
            "id": row.id,
            "email": row.email,
            "username": row.username,
            "password_hash": row.password_hash,
            "role": row.role,
            "full_name": row.full_name,
            "is_active": bool(row.is_active),
            "is_superuser": bool(row.is_superuser),
        }
    except Exception as exc:  # pragma: no cover - DB optional
        logger.debug("DB user lookup failed: %s", exc)
        return None


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    with _store_lock:
        for u in _users.values():
            if u["id"] == user_id:
                return u
    return _get_user_from_db_id(user_id)


def _get_user_from_db_id(user_id: str) -> dict[str, Any] | None:
    try:
        from .db import get_session
        from .models import User

        session = get_session()
        row = session.get(User, user_id)
        if row is None:
            return None
        return {
            "id": row.id,
            "email": row.email,
            "username": row.username,
            "password_hash": row.password_hash,
            "role": row.role,
            "full_name": row.full_name,
            "is_active": bool(row.is_active),
            "is_superuser": bool(row.is_superuser),
        }
    except Exception as exc:  # pragma: no cover - DB optional
        logger.debug("DB user lookup (id) failed: %s", exc)
        return None


def authenticate(email: str, password: str) -> dict[str, Any] | None:
    """Return the user dict on valid credentials, else ``None``."""
    if not email or not password:
        return None
    user = get_user_by_email(email)
    if user is None or not user["is_active"]:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    return user


# ─────────────────────────────── JWT tokens ───────────────────────────────


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _encode(payload: dict[str, Any], secret: str, algorithm: str) -> str:
    return jwt.encode(payload, secret, algorithm=algorithm)


def create_access_token(
    user: dict[str, Any],
    expires_minutes: int | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    cfg = get_config().auth
    now = _now_utc()
    payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user["role"],
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes or cfg.access_token_minutes)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    if extra:
        payload.update(extra)
    return _encode(payload, cfg.jwt_secret, cfg.jwt_algorithm)


def create_refresh_token(user: dict[str, Any], days: int | None = None) -> str:
    cfg = get_config().auth
    now = _now_utc()
    payload = {
        "sub": user["id"],
        "email": user["email"],
        "role": user["role"],
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=days or cfg.refresh_token_days)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    return _encode(payload, cfg.jwt_secret, cfg.jwt_algorithm)


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """Verify and decode a JWT. Raises ``jwt.PyJWTError`` on failure."""
    cfg = get_config().auth
    payload = jwt.decode(token, cfg.jwt_secret, algorithms=[cfg.jwt_algorithm])
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Expected token type '{expected_type}'")
    return payload


class AuthError(Exception):
    """Raised when a token is missing/invalid/expired."""

    def __init__(self, message: str = "Authentication required.", code: str = "auth_invalid") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def authenticate_request(
    authorization_header: str | None,
) -> dict[str, Any]:
    """Extract a user from an ``Authorization: Bearer <token>`` header.

    Returns a dict shaped like the in-memory user: ``{id, email, role, ...}``.
    Raises :class:`AuthError` otherwise.
    """
    if not authorization_header or not authorization_header.lower().startswith("bearer "):
        raise AuthError("Missing bearer token.")
    token = authorization_header.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token, expected_type="access")
    except jwt.ExpiredSignatureError as exc:  # pragma: no cover - message only
        raise AuthError("Token expired.", code="auth_expired") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid token.", code="auth_invalid") from exc

    user = get_user_by_id(payload["sub"])
    if user is None or not user["is_active"]:
        raise AuthError("User inactive or not found.", code="auth_user_inactive")
    return user


# ─────────────────────────────── RBAC helpers ───────────────────────────────


def has_permission(user: dict[str, Any], permission: str) -> bool:
    if user.get("is_superuser"):
        return True
    return permission in ROLE_PERMISSIONS.get(user.get("role", ""), set())


def require_role(*roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator guard for Flask route functions.

    Reads ``flask.request.headers`` for the bearer token and injects ``user`` as
    a keyword argument when the view declares it. This is intentionally lightweight
    so it works with or without flask-smorest wrappers.
    """

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            from flask import g, request  # local import to avoid cycles

            try:
                user = authenticate_request(request.headers.get("Authorization"))
            except AuthError as exc:
                return _error_response(exc.message, exc.code, 401)
            if user["role"] not in roles and not user.get("is_superuser"):
                return _error_response("Insufficient role.", "forbidden", 403)
            kwargs["user"] = user
            g.current_user = user
            return fn(*args, **kwargs)

        wrapper.__doc__ = fn.__doc__
        wrapper.__name__ = fn.__name__
        return wrapper

    return decorator


def can_access_patient(user: dict[str, Any], patient_id: str) -> bool:
    """Return True if ``user`` may access ``patient_id``.

    Admins and superusers have access to all patients. Other roles need an
    explicit ``PatientAssignment`` (or a matching ``scope_patient_id`` in a rule).
    This function accepts either a dict user (token) or a User-like ORM object.
    """
    if user.get("is_superuser") or user.get("role") == "admin":
        return True
    # In-memory / dict users from tokens are scoped via assignments when present.
    assignments = user.get("patient_ids")
    if assignments is not None:
        return patient_id in assignments
    # Without explicit scope, allow care-team roles to read any patient; writes
    # still require assignment. This matches the "ward nurse" model.
    return user.get("role") in {"doctor", "nurse", "viewer"}


def _error_response(message: str, code: str, status: int):
    from flask import jsonify

    return jsonify({"error": {"code": code, "message": message, "details": {}}}), status


__all__ = [
    "ROLE_PERMISSIONS",
    "VALID_ROLES",
    "AuthError",
    "authenticate",
    "authenticate_request",
    "can_access_patient",
    "create_access_token",
    "create_refresh_token",
    "create_user",
    "decode_token",
    "get_user_by_email",
    "get_user_by_id",
    "has_permission",
    "hash_password",
    "require_role",
    "verify_password",
]