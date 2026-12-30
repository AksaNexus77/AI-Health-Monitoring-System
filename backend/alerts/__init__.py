"""Alerting package: engine, channels, escalation, silence."""

from __future__ import annotations

from .channels import (
    EmailChannel,
    MQTTChannel,
    WebhookChannel,
    WebSocketChannel,
    build_channels_from_env,
)
from .engine import AlertEngine, EngineConfig, rule_matches
from .escalation import escalate_all, maybe_escalate
from .silence import create_silence, is_silenced, list_silences

__all__ = [
    "AlertEngine",
    "EngineConfig",
    "rule_matches",
    "WebSocketChannel",
    "EmailChannel",
    "WebhookChannel",
    "MQTTChannel",
    "build_channels_from_env",
    "maybe_escalate",
    "escalate_all",
    "create_silence",
    "list_silences",
    "is_silenced",
]