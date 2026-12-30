"""Cloud sync package: MQTT publisher + adapters + service."""

from __future__ import annotations

from typing import Any

from .publisher import (
    AwsIotAdapter,
    CloudSyncService,
    HttpWebhookAdapter,
    MqttPublisher,
    RedisQueue,
)

__all__ = [
    "MqttPublisher",
    "RedisQueue",
    "CloudSyncService",
    "AwsIotAdapter",
    "HttpWebhookAdapter",
]


def build_publisher_from_env(redis_client: Any | None = None) -> MqttPublisher | None:
    """Create a cloud publisher from env, or None when cloud is disabled."""
    import os

    if os.environ.get("CLOUD_ENABLED", "false").lower() != "true":
        return None
    return MqttPublisher(
        broker=os.environ.get("MQTT_BROKER", "localhost"),
        port=int(os.environ.get("MQTT_PORT", "1883")),
        topic_prefix=os.environ.get("MQTT_TOPIC_PREFIX", "ai-hms/vitals"),
        qos=int(os.environ.get("MQTT_QOS", "1")),
        tls=os.environ.get("MQTT_TLS", "false").lower() == "true",
        username=os.environ.get("MQTT_USERNAME") or None,
        password=os.environ.get("MQTT_PASSWORD") or None,
        redis_client=redis_client,
        client_id=os.environ.get("MQTT_CLIENT_ID", "ai-hms-cloud"),
    )


def build_adapters_from_env() -> list[Any]:
    """Build optional AWS IoT / HTTP webhook adapters from env."""
    import os

    adapters: list[Any] = []
    aws_endpoint = os.environ.get("AWS_IOT_ENDPOINT")
    if aws_endpoint:
        adapters.append(AwsIotAdapter(endpoint=aws_endpoint))
    webhook_url = os.environ.get("WEBHOOK_URL")
    if webhook_url:
        adapters.append(HttpWebhookAdapter(webhook_url))
    return adapters