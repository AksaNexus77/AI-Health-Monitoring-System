"""Alert escalation logic: Warning -> Critical after N minutes (unacknowledged)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from ..app.db import get_session
from ..app.models import Alert, AlertRule, AuditLog, utcnow

logger = logging.getLogger("AI-HMS.alerts.escalation")


def escalation_minutes(rule: AlertRule | None, default_minutes: int) -> int:
    if rule is not None and rule.escalate_after_minutes is not None:
        return int(rule.escalate_after_minutes)
    return int(default_minutes)


def maybe_escalate(
    alert: Alert,
    rule: AlertRule | None,
    *,
    default_minutes: int,
    now: datetime | None = None,
) -> bool:
    """Escalate ``alert`` if warning and older than the window. Returns True if escalated."""
    if alert.severity != "warning" or alert.acknowledged_at is not None or alert.resolved_at is not None:
        return False
    now = now or utcnow()
    minutes = escalation_minutes(rule, default_minutes)
    if (now - alert.fired_at) < timedelta(minutes=minutes):
        return False
    alert.escalated_at = now
    alert.escalated_from = alert.severity
    alert.severity = "critical"
    session = get_session()
    session.add(
        AuditLog(
            at=now,
            action="alert.escalate",
            resource_type="alert",
            resource_id=alert.id,
            patient_id=alert.patient_id,
            outcome="success",
            detail={"from": "warning", "to": "critical", "after_minutes": minutes},
        )
    )
    session.commit()
    return True


def escalate_all(
    *,
    default_minutes: int,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Scan for warnings past their window and escalate them."""
    session = get_session()
    rows = (
        session.query(Alert)
        .filter(Alert.severity == "warning", Alert.acknowledged_at.is_(None), Alert.resolved_at.is_(None))
        .limit(limit)
        .all()
    )
    escalated: list[dict[str, Any]] = []
    for alert in rows:
        rule = session.get(AlertRule, alert.rule_id) if alert.rule_id else None
        if maybe_escalate(alert, rule, default_minutes=default_minutes):
            escalated.append({"id": alert.id, "patient_id": alert.patient_id, "severity": "critical"})
    return escalated


__all__ = ["escalation_minutes", "maybe_escalate", "escalate_all"]