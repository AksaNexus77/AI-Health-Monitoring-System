"""Append-only audit logging for AI-HMS.

Every state-changing operation and auth event should be recorded via
``audit_log``. The helper accepts a SQLAlchemy session and persists a row; it
never raises on write failure so logging cannot break the primary request
(logs are emitted at ERROR instead).
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog, utcnow

logger = logging.getLogger("AI-HMS.audit")


def log_audit(
    session: Session,
    *,
    action: str,
    resource_type: str,
    actor_id: str | None = None,
    actor_email: str | None = None,
    resource_id: str | None = None,
    patient_id: str | None = None,
    outcome: str = "success",
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditLog | None:
    """Persist an audit entry. Returns the created row or ``None`` on failure."""
    try:
        entry = AuditLog(
            at=utcnow(),
            actor_id=actor_id,
            actor_email=actor_email,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            patient_id=patient_id,
            outcome=outcome,
            detail=detail or {},
            ip_address=ip_address,
            user_agent=user_agent,
        )
        session.add(entry)
        session.flush()
        return entry
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Failed to write audit log (%s): %s", action, exc)
        return None


def audit_from_request(
    session: Session,
    *,
    action: str,
    resource_type: str,
    user: dict[str, Any] | None = None,
    resource_id: str | None = None,
    patient_id: str | None = None,
    outcome: str = "success",
    detail: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditLog | None:
    """Convenience wrapper that pulls actor info from a request-context user."""
    return log_audit(
        session,
        action=action,
        resource_type=resource_type,
        actor_id=(user or {}).get("id"),
        actor_email=(user or {}).get("email"),
        resource_id=resource_id,
        patient_id=patient_id,
        outcome=outcome,
        detail=detail,
        ip_address=ip_address,
        user_agent=user_agent,
    )


__all__ = ["audit_from_request", "log_audit"]