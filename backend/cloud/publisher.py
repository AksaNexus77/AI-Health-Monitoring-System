"""Cloud sync: resilient MQTT with Redis offline queue, QoS 1, TLS, and adapters.

Design:
- ``MqttPublisher`` connects to a broker (paho), publishes per-patient topics
  (``<prefix>/<patient_id>/vitals``) at QoS 1, and on failure enqueues the
  payload into a Redis list for offline replay.
- ``RedisQueue`` backs the offline buffer (and can be a no-op when Redis is
  unavailable, falling back to an in-memory deque).
- Adapters: ``AwsIotAdapter`` (AWS IoT Core, MQTT over WebSockets/JSON) and
  ``HttpWebhookAdapter`` (generic HTTP POST) share the same ``publish`` contract.
- ``CloudSyncService`` ties publishing + queue replay + status tracking, and is
  what ``/api/v1/cloud/status`` reports.
"""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from typing import Any, Protocol

logger = logging.getLogger("AI-HMS.cloud")

DEFAULT_TOPIC_TEMPLATE = "{prefix}/{patient_id}/vitals"


class PubSub(Protocol):
    def publish(self, topic: str, payload: str, qos: int = 1) -> Any: ...

    def is_connected(self) -> bool: ...


class RedisQueue:
    """Redis list-based offline queue with in-memory fallback."""

    def __init__(self, client: Any, key: str = "ai-hms:cloud:queue", maxlen: int = 10000) -> None:
        self._client = client
        self._key = key
        self._maxlen = maxlen
        self._mem: deque[str] = deque(maxlen=maxlen)
        self._available = client is not None

    @property
    def available(self) -> bool:
        return self._available

    def enqueue(self, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload)
        if self._available:
            try:
                self._client.rpush(self._key, raw)
                self._client.ltrim(self._key, -self._maxlen, -1)
                return
            except Exception as exc:
                logger.warning("Redis enqueue failed; buffering in memory: %s", exc)
                self._available = False
        self._mem.append(raw)

    def drain(self, limit: int = 100) -> list[dict[str, Any]]:
        items: list[str] = []
        if self._available:
            try:
                raw = self._client.lpop(self._key)
                # Pop up to limit in a loop
                for _ in range(limit):
                    if raw is None:
                        break
                    items.append(raw)
                    raw = self._client.lpop(self._key)
                return [json.loads(r) for r in items]
            except Exception as exc:
                logger.warning("Redis drain failed: %s", exc)
                self._available = False
        while len(items) < limit and self._mem:
            items.append(self._mem.popleft())
        return [json.loads(r) for r in items]

    def size(self) -> int:
        if self._available:
            try:
                return int(self._client.llen(self._key))
            except Exception:
                return len(self._mem)
        return len(self._mem)


class MqttPublisher:
    """Resilient MQTT publisher with Redis-backed offline queue."""

    def __init__(
        self,
        *,
        broker: str,
        port: int = 1883,
        topic_prefix: str = "ai-hms/vitals",
        qos: int = 1,
        tls: bool = False,
        username: str | None = None,
        password: str | None = None,
        redis_client: Any = None,
        client_id: str = "ai-hms-cloud",
    ) -> None:
        self.broker = broker
        self.port = port
        self.topic_prefix = topic_prefix
        self.qos = max(0, min(2, qos))
        self.tls = tls
        self.username = username
        self.password = password
        self.client_id = client_id
        self._client: PubSub | None = None
        self._queue = RedisQueue(redis_client)
        self.connected = False
        self.last_error: str | None = None
        self.last_sync_at: float | None = None

    # ── Topic templates ────────────────────────────────────────────────────

    def topic_for(self, patient_id: str, kind: str = "vitals") -> str:
        # Layout: <prefix>/<patient_id>/<kind>
        return f"{self.topic_prefix}/{patient_id}/{kind}"

    # ── Connection / publish ────────────────────────────────────────────────

    def _connect(self) -> PubSub | None:
        if self._client is not None:
            return self._client
        try:
            import paho.mqtt.client as mqtt

            client = mqtt.Client(client_id=self.client_id)
            if self.username:
                client.username_pw_set(self.username, self.password)
            if self.tls:
                client.tls_set()
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.connect(self.broker, self.port, keepalive=30)
            client.loop_start()
            self._client = client
            return client
        except Exception as exc:
            self.last_error = str(exc)
            logger.error("MQTT connect failed: %s", exc)
            return None

    def _on_connect(self, client, userdata, flags, rc):  # pragma: no cover - broker cb
        self.connected = rc == 0
        if self.connected:
            logger.info("MQTT connected to %s", self.broker)

    def _on_disconnect(self, client, userdata, rc):  # pragma: no cover - broker cb
        self.connected = False
        logger.warning("MQTT disconnected (rc=%s)", rc)

    def is_connected(self) -> bool:
        if self._client is None:
            self._connect()
        if self._client is None:
            return False
        try:
            self.connected = bool(getattr(self._client, "is_connected", lambda: False)())
        except Exception:
            self.connected = False
        return self.connected

    def publish(self, patient_id: str, payload: dict[str, Any], kind: str = "vitals") -> bool:
        """Publish a payload; on failure, queue it offline. Returns True if published."""
        topic = self.topic_for(patient_id, kind)
        if not self.is_connected():
            self._queue.enqueue({"topic": topic, "payload": payload, "patient_id": patient_id})
            self.last_error = self.last_error or "offline: queued"
            return False
        try:
            assert self._client is not None
            info = self._client.publish(topic, json.dumps(payload), qos=self.qos)
            # paho returns a result code; treat rc==0 as success.
            rc = getattr(info, "rc", 0)
            if rc != 0:
                raise RuntimeError(f"publish rc={rc}")
            self.last_sync_at = time.time()
            self.last_error = None
            return True
        except Exception as exc:
            self.last_error = str(exc)
            self._queue.enqueue({"topic": topic, "payload": payload, "patient_id": patient_id})
            return False

    def replay(self, limit: int = 100) -> int:
        """Replay queued payloads to the broker; returns number published."""
        published = 0
        for item in self._queue.drain(limit):
            try:
                ok = self.publish(item["patient_id"], item["payload"], kind=_kind_from_topic(item.get("topic", "")))
                if ok:
                    published += 1
            except Exception as exc:  # pragma: no cover - defensive
                logger.error("Replay failed: %s", exc)
        if published:
            self.last_sync_at = time.time()
        return published

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.is_connected(),
            "broker": self.broker,
            "qos": self.qos,
            "tls": self.tls,
            "queued": self._queue.size(),
            "last_sync_at": self.last_sync_at,
            "last_error": self.last_error,
        }


def _kind_from_topic(topic: str) -> str:
    # Topics end with /vitals by default; derive anything else after the patient segment.
    parts = topic.rstrip("/").split("/")
    return parts[-1] if parts else "vitals"


# ─────────────────────────────── Adapters ───────────────────────────────


class AwsIotAdapter:
    """AWS IoT Core adapter (MQTT, optional custom endpoint)."""

    name = "aws_iot"

    def __init__(self, *, endpoint: str, topic_prefix: str = "ai-hms/vitals", qos: int = 1, **mqtt_kwargs: Any) -> None:
        self.endpoint = endpoint
        self.topic_prefix = topic_prefix
        self.qos = qos
        self._mqtt_kwargs = mqtt_kwargs
        self._publisher: MqttPublisher | None = None

    def publish(self, patient_id: str, payload: dict[str, Any]) -> bool:
        if self._publisher is None:
            self._publisher = MqttPublisher(
                broker=self.endpoint,
                topic_prefix=self.topic_prefix,
                qos=self.qos,
                **self._mqtt_kwargs,
            )
        return self._publisher.publish(patient_id, payload)

    def status(self) -> dict[str, Any]:
        if self._publisher is None:
            return {"connected": False, "queued": 0}
        return self._publisher.status()


class HttpWebhookAdapter:
    """Generic HTTP webhook adapter (JSON POST)."""

    name = "webhook"

    def __init__(self, url: str, timeout: float = 5.0) -> None:
        self.url = url
        self.timeout = timeout

    def publish(self, patient_id: str, payload: dict[str, Any]) -> bool:
        try:
            import requests

            resp = requests.post(self.url, json={**payload, "patient_id": patient_id}, timeout=self.timeout)
            return 200 <= resp.status_code < 300
        except Exception as exc:
            logger.error("Webhook publish failed: %s", exc)
            return False

    def status(self) -> dict[str, Any]:
        return {"connected": True, "url": self.url, "queued": 0}


class CloudSyncService:
    """Coordinates publishing, replay and status across adapters."""

    def __init__(self, publisher: MqttPublisher | None = None, adapters: list[Any] | None = None) -> None:
        self.publisher = publisher
        self.adapters = adapters or []

    def publish(self, patient_id: str, payload: dict[str, Any]) -> bool:
        ok = False
        if self.publisher is not None:
            ok = self.publisher.publish(patient_id, payload) or ok
        for adapter in self.adapters:
            try:
                ok = adapter.publish(patient_id, payload) or ok
            except Exception as exc:  # pragma: no cover - defensive
                logger.error("Adapter %s publish failed: %s", getattr(adapter, "name", "?"), exc)
        return ok

    def replay(self) -> int:
        total = 0
        if self.publisher is not None:
            total += self.publisher.replay()
        return total

    def status(self) -> dict[str, Any]:
        status: dict[str, Any] = {"connected": False, "queued": 0, "last_sync_at": None, "last_error": None}
        if self.publisher is not None:
            p = self.publisher.status()
            status.update(p)
        if self.adapters:
            status["adapters"] = [a.status() for a in self.adapters]
        return status


__all__ = [
    "RedisQueue",
    "MqttPublisher",
    "CloudSyncService",
    "AwsIotAdapter",
    "HttpWebhookAdapter",
]