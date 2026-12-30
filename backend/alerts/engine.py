"""Alert rules engine: DB-driven rules with dedup/cooldown/escalation.

Design:
- A rule is (metric, operator, threshold, severity, cooldown, channels, scope).
- On each reading, the engine evaluates all enabled rules (scoped to the
  patient or global) and fires an Alert when the condition holds and the
  per-rule cooldown has elapsed.
- Escalation: an unacknowledged warning escalates to critical after
  ``escalate_after_minutes`` (rule-level or global default).
- Silences (maintenance windows) suppress firing for matching scope/time.
- Every fire is audit-logged.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from ..app.db import get_session
from ..app.models import Alert, AlertRule, AuditLog, SilenceWindow, utcnow
from .channels import Channel, dispatch

logger = logging.getLogger("AI-HMS.alerts.engine")


def _get_nested(data: dict[str, Any], path: str) -> Any:
    cur: Any = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == "<":
        return value < threshold
    if op == "<=":
        return value <= threshold
    if op == ">":
        return value > threshold
    if op == ">=":
        return value >= threshold
    raise ValueError(f"Unsupported operator: {op}")


def rule_matches(rule: AlertRule, values: dict[str, Any]) -> bool:
    value = _get_nested(values, rule.metric)
    if value is None:
        # Try top-level metric name without the "vitals." prefix if present.
        value = values.get(rule.metric)
    if value is None:
        return False
    try:
        return _compare(float(value), rule.operator, float(rule.threshold))
    except (TypeError, ValueError):
        return False


def _is_silenced(
    session,
    patient_id: str | None,
    rule: AlertRule,
    at: datetime,
) -> bool:
    stmt = session.query(SilenceWindow).filter(SilenceWindow.ends_at > at)
    if patient_id:
        stmt = stmt.filter((SilenceWindow.patient_id.is_(None)) | (SilenceWindow.patient_id == patient_id))
    if rule.id is not None:
        stmt = stmt.filter((SilenceWindow.rule_id.is_(None)) | (SilenceWindow.rule_id == rule.id))
    return bool(session.query(stmt.exists()).scalar())


@dataclass
class EngineConfig:
    default_cooldown_seconds: int = 60
    escalation_after_minutes: int = 5
    escalation_steps: int = 1


class AlertEngine:
    def __init__(self, config: EngineConfig | None = None, channels: list[Channel] | None = None) -> None:
        self.config = config or EngineConfig()
        self.channels = channels or []

    # ── Evaluation ─────────────────────────────────────────────────────────

    def evaluate(
        self,
        patient_id: str,
        values: dict[str, Any],
        *,
        triggered_rules: list[AlertRule] | None = None,
        actor_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate rules for a reading; fire any that pass dedup/silence.

        Returns a list of fired alert payloads.
        """
        session = get_session()
        fired: list[dict[str, Any]] = []
        rules = triggered_rules or session.query(AlertRule).filter(AlertRule.is_enabled.is_(True)).all()
        now = utcnow()

        for rule in rules:
            if rule.id is not None and not rule_matches(rule, values):
                continue
            cooldown = rule.cooldown_seconds or self.config.default_cooldown_seconds
            # Dedup/cooldown: skip if an active alert for this rule fired recently.
            cutoff = now - timedelta(seconds=cooldown)
            recent = (
                session.query(Alert)
                .filter(
                    Alert.rule_id == rule.id,
                    Alert.patient_id == patient_id,
                    Alert.fired_at >= cutoff,
                )
                .first()
            )
            if recent is not None:
                continue
            if _is_silenced(session, patient_id, rule, now):
                logger.debug("Rule %s silenced for patient %s", rule.id, patient_id)
                continue

            value = _get_nested(values, rule.metric) or values.get(rule.metric)
            alert = Alert(
                id=str(uuid.uuid4()),
                patient_id=patient_id,
                rule_id=rule.id,
                severity=rule.severity,
                title=rule.name,
                message=self._render(rule, value),
                metric=rule.metric,
                value=float(value) if value is not None else None,
                threshold=float(rule.threshold),
                fired_at=now,
                metadata_={"source": "engine"},
            )
            session.add(alert)
            session.flush()

            payload = {
                "id": alert.id,
                "patient_id": patient_id,
                "severity": alert.severity,
                "title": alert.title,
                "message": alert.message,
                "metric": alert.metric,
                "value": alert.value,
                "threshold": alert.threshold,
                "timestamp": now.isoformat() + "Z",
            }
            fired.append(payload)

            # Dispatch to channels (best-effort; errors are logged, not raised).
            for channel in self._channels_for(rule):
                try:
                    dispatch(channel, payload)
                except Exception as exc:  # pragma: no cover - external I/O
                    logger.error("Channel %s dispatch failed: %s", getattr(channel, "name", "?"), exc)

        if fired:
            for p in fired:
                session.add(
                    AuditLog(
                        at=now,
                        actor_id=actor_id,
                        action="alert.fire",
                        resource_type="alert",
                        resource_id=p["id"],
                        patient_id=patient_id,
                        outcome="success",
                        detail={"rule_id": next((r.id for r in rules if r.name == p["title"]), None)},
                    )
                )
        session.commit()
        return fired

    def _channels_for(self, rule: AlertRule) -> list[Channel]:
        channels: list[Channel] = []
        wanted = set(rule.channels or [])
        for channel in self.channels:
            if channel.name in wanted:
                channels.append(channel)
        # Always include websocket if present (real-time UI), regardless.
        if not any(c.name == "websocket" for c in channels):
            ws = next((c for c in self.channels if c.name == "websocket"), None)
            if ws is not None:
                channels.append(ws)
        return channels

    @staticmethod
    def _render(rule: AlertRule, value: Any) -> str:
        if value is None:
            return f"{rule.name} threshold exceeded ({rule.metric} {rule.operator} {rule.threshold})"
        try:
            return f"{rule.name}: {rule.metric} {rule.operator} {rule.threshold} (got {float(value):.2f})"
        except (TypeError, ValueError):
            return f"{rule.name}: {rule.metric} {rule.operator} {rule.threshold} (got {value})"

    # ── Escalation sweep ───────────────────────────────────────────────────

    def sweep_escalations(self) -> list[dict[str, Any]]:
        """Escalate unacknowledged alerts past their rule's escalation window."""
        session = get_session()
        escalated: list[dict[str, Any]] = []
        threshold_min = self.config.escalation_after_minutes
        cutoff = utcnow() - timedelta(minutes=threshold_min)
        rows = (
            session.query(Alert)
            .filter(
                Alert.acknowledged_at.is_(None),
                Alert.resolved_at.is_(None),
                Alert.severity == "warning",
                Alert.fired_at <= cutoff,
            )
            .all()
        )
        for alert in rows:
            rule = session.get(AlertRule, alert.rule_id) if alert.rule_id else None
            minutes = rule.escalate_after_minutes if rule and rule.escalate_after_minutes else threshold_min
            if (utcnow() - alert.fired_at) < timedelta(minutes=minutes):
                continue
            alert.escalated_at = utcnow()
            alert.escalated_from = alert.severity
            alert.severity = "critical"
            session.add(
                AuditLog(
                    at=utcnow(),
                    action="alert.escalate",
                    resource_type="alert",
                    resource_id=alert.id,
                    patient_id=alert.patient_id,
                    outcome="success",
                    detail={"from": "warning", "to": "critical"},
                )
            )
            escalated.append(
                {
                    "id": alert.id,
                    "patient_id": alert.patient_id,
                    "severity": "critical",
                    "escalated_from": "warning",
                }
            )
        if escalated:
            session.commit()
        return escalated


__all__ = ["AlertEngine", "EngineConfig", "rule_matches"]