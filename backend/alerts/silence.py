"""Alert silence / maintenance-window helpers."""

from __future__ import annotations

import logging
from datetime import datetime

from ..app.db import get_session
from ..app.models import SilenceWindow, utcnow

logger = logging.getLogger("AI-HMS.alerts.silence")


def create_silence(
    *,
    patient_id: str | None,
    rule_id: str | None,
    starts_at: datetime,
    ends_at: datetime,
    reason: str,
    created_by: str | None = None,
) -> SilenceWindow:
    if ends_at <= starts_at:
        raise ValueError("ends_at must be after starts_at")
    session = get_session()
    window = SilenceWindow(
        patient_id=patient_id,
        rule_id=rule_id,
        starts_at=starts_at,
        ends_at=ends_at,
        reason=reason,
        created_by=created_by,
    )
    session.add(window)
    session.commit()
    return window


def list_silences(patient_id: str | None = None) -> list[SilenceWindow]:
    session = get_session()
    stmt = session.query(SilenceWindow)
    if patient_id:
        stmt = stmt.filter(SilenceWindow.patient_id == patient_id)
    return stmt.order_by(SilenceWindow.starts_at.desc()).all()


def is_silenced(
    *,
    patient_id: str | None,
    rule_id: str | None,
    at: datetime | None = None,
) -> bool:
    """Return True if a silence window covers the scope at ``at`` (default now)."""
    at = at or utcnow()
    session = get_session()
    stmt = session.query(SilenceWindow).filter(SilenceWindow.ends_at > at, SilenceWindow.starts_at <= at)
    if patient_id:
        stmt = stmt.filter((SilenceWindow.patient_id.is_(None)) | (SilenceWindow.patient_id == patient_id))
    if rule_id:
        stmt = stmt.filter((SilenceWindow.rule_id.is_(None)) | (SilenceWindow.rule_id == rule_id))
    return bool(session.query(stmt.exists()).scalar())


__all__ = ["create_silence", "list_silences", "is_silenced"]