"""Alert notification channels: WebSocket, email, webhook, MQTT.

Channels are transport-agnostic wrappers over a common ``dispatch`` interface.
Each channel is best-effort: failures are logged by the engine and never raised
into the alerting path.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Protocol

logger = logging.getLogger("AI-HMS.alerts.channels")


class Channel(Protocol):
    """A notification channel with a name and a dispatch method."""

    name: str

    def dispatch(self, payload: dict[str, Any]) -> None:  # pragma: no cover - protocol
        ...


class WebSocketChannel:
    """Broadcasts an alert over the existing SocketIO server."""

    name = "websocket"

    def __init__(self, socketio: Any) -> None:
        self._socketio = socketio

    def dispatch(self, payload: dict[str, Any]) -> None:
        if self._socketio is not None:
            self._socketio.emit("alert", payload)


class EmailChannel:
    """Sends critical alerts via SMTP (configurable)."""

    name = "email"

    def __init__(
        self,
        *,
        smtp_host: str,
        smtp_port: int,
        user: str,
        password: str,
        recipient: str,
        enabled: bool = True,
    ) -> None:
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.user = user
        self.password = password
        self.recipient = recipient
        self.enabled = enabled

    def dispatch(self, payload: dict[str, Any]) -> None:
        if not self.enabled or payload.get("severity") != "critical":
            return
        try:
            import smtplib
            from email.mime.text import MIMEText

            msg = MIMEText(f"{payload['title']}\n\n{payload['message']}\n\nPatient: {payload['patient_id']}")
            msg["Subject"] = f"AI-HMS {payload['severity'].upper()}: {payload['title']}"
            msg["From"] = self.user
            msg["To"] = self.recipient
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as server:
                server.starttls()
                if self.user:
                    server.login(self.user, self.password)
                server.send_message(msg)
            logger.info("Alert email sent to %s", self.recipient)
        except Exception as exc:
            logger.error("Email dispatch failed: %s", exc)


class WebhookChannel:
    """Posts alerts to an HTTP webhook URL."""

    name = "webhook"

    def __init__(self, url: str, enabled: bool = True, timeout: float = 5.0) -> None:
        self.url = url
        self.enabled = enabled
        self.timeout = timeout

    def dispatch(self, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return
        try:
            import requests

            requests.post(self.url, json=payload, timeout=self.timeout)
            logger.info("Alert webhook delivered")
        except Exception as exc:
            logger.error("Webhook dispatch failed: %s", exc)


class MQTTChannel:
    """Publishes alerts to an MQTT topic (via paho if available)."""

    name = "mqtt"

    def __init__(self, broker: str, port: int = 1883, topic: str = "ai-hms/alerts", tls: bool = False) -> None:
        self.broker = broker
        self.port = port
        self.topic = topic
        self.tls = tls
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import paho.mqtt.client as mqtt

            self._client = mqtt.Client()
            if self.tls:
                self._client.tls_set()
            self._client.connect(self.broker, self.port, keepalive=30)
            self._client.loop_start()
        except Exception as exc:
            logger.error("MQTT client init failed: %s", exc)
            self._client = None
        return self._client

    def dispatch(self, payload: dict[str, Any]) -> None:
        client = self._ensure_client()
        if client is None:
            return
        try:
            client.publish(self.topic, __import__("json").dumps(payload), qos=1)
        except Exception as exc:
            logger.error("MQTT publish failed: %s", exc)


def build_channels_from_env(socketio: Any = None) -> list[Channel]:
    """Instantiate channels enabled via environment variables."""
    channels: list[Channel] = []
    if socketio is not None:
        channels.append(WebSocketChannel(socketio))

    if os.environ.get("ALERT_EMAIL_ENABLED", "false").lower() == "true":
        channels.append(
            EmailChannel(
                smtp_host=os.environ.get("SMTP_HOST", "smtp.gmail.com"),
                smtp_port=int(os.environ.get("SMTP_PORT", "587")),
                user=os.environ.get("SMTP_USER", ""),
                password=os.environ.get("SMTP_PASS", ""),
                recipient=os.environ.get("ALERT_RECIPIENT", ""),
            )
        )

    webhook_url = os.environ.get("ALERT_WEBHOOK_URL")
    if webhook_url:
        channels.append(WebhookChannel(webhook_url))

    if os.environ.get("CLOUD_ENABLED", "false").lower() == "true":
        channels.append(
            MQTTChannel(
                broker=os.environ.get("MQTT_BROKER", "localhost"),
                port=int(os.environ.get("MQTT_PORT", "1883")),
                topic=os.environ.get("MQTT_ALERT_TOPIC", "ai-hms/alerts"),
                tls=os.environ.get("MQTT_TLS", "false").lower() == "true",
            )
        )
    return channels


def dispatch(channel: Channel, payload: dict[str, Any]) -> None:
    """Invoke a channel's dispatch (typed loosely to support protocols)."""
    channel.dispatch(payload)


__all__ = [
    "Channel",
    "WebSocketChannel",
    "EmailChannel",
    "WebhookChannel",
    "MQTTChannel",
    "build_channels_from_env",
    "dispatch",
]