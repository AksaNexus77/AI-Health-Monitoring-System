"""Cloud sync status route (v1).

Returns the health of the cloud pipeline (MQTT connection, offline queue depth,
adapter status). Works whether or not cloud sync is enabled.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC
from typing import Any

from flask import Blueprint, jsonify

from ..app.db import get_session
from ..app.models import CloudSyncStatus
from ..app.security import get_current_user, json_error

logger = logging.getLogger("AI-HMS.routes.cloud")

bp = Blueprint("cloud", __name__, url_prefix="/api/v1/cloud")

# A lightweight process-local publisher used when no real broker is configured
# so the status endpoint and tests have a deterministic backend.
_instance: dict[str, Any] = {}
_lock = threading.Lock()


def _get_service():
    with _lock:
        if "service" not in _instance:
            from ..cloud import CloudSyncService, build_adapters_from_env, build_publisher_from_env

            publisher = build_publisher_from_env()
            # If cloud is disabled, still return a service with a "simulated"
            # publisher so status is meaningful and testable.
            if publisher is None:
                from ..cloud.publisher import MqttPublisher

                publisher = MqttPublisher(broker="localhost", qos=1, redis_client=None)
                # Force offline mode (will queue rather than emit).
            adapters = build_adapters_from_env()
            _instance["service"] = CloudSyncService(publisher=publisher, adapters=adapters)
        return _instance["service"]


@bp.route("/status", methods=["GET"])
def cloud_status():
    user = get_current_user()
    if user is None:
        return json_error("auth_required", "Authentication required.", 401)
    # Persist a status snapshot for observability/drift (best-effort).
    service = _get_service()
    status = service.status()
    session = get_session()
    row = session.query(CloudSyncStatus).first()
    if row is None:
        row = CloudSyncStatus(id=1)
        session.add(row)
    row.connected = bool(status.get("connected"))
    row.queued = int(status.get("queued") or 0)
    row.last_error = status.get("last_error")
    if status.get("last_sync_at"):
        row.last_sync_at = _ts_to_datetime(status["last_sync_at"])
    session.commit()
    return jsonify(status)


def _ts_to_datetime(ts: float):
    from datetime import datetime

    return datetime.fromtimestamp(ts, tz=UTC).replace(tzinfo=None)


# Convenience for tests / ops to reset the singleton (e.g. after config change).
def reset_cloud_service() -> None:
    with _lock:
        _instance.pop("service", None)