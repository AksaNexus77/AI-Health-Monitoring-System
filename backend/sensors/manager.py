"""Sensor manager: composition, health checks, reconnect and filtering.

The manager is device-agnostic and stateless w.r.t. patients (a sensor reads
physiological signals; the caller associates them with a patient/session). It
supports:
- Composition of multiple sensors (pulse ox, ECG, temperature).
- Per-sensor health snapshots and aggregate health.
- Automatic reconnect on read failure (best-effort).
- Signal-quality filtering before values are emitted.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .base import BaseSensor
from .filtering import FilterConfig, MetricFilter

logger = logging.getLogger("AI-HMS.sensors.manager")


class SensorManager:
    def __init__(
        self,
        sensors: list[BaseSensor] | None = None,
        *,
        filter_config: FilterConfig | None = None,
        enable_filtering: bool = True,
    ) -> None:
        self.sensors: list[BaseSensor] = sensors or []
        self.filter_config = filter_config or FilterConfig()
        self.enable_filtering = enable_filtering
        self._filters: dict[str, MetricFilter] = {}

    # ── Composition ────────────────────────────────────────────────────────

    def add(self, sensor: BaseSensor) -> None:
        self.sensors.append(sensor)

    def get(self, name: str) -> BaseSensor | None:
        for s in self.sensors:
            if s.name == name:
                return s
        return None

    # ── Lifecycle ──────────────────────────────────────────────────────────

    def connect_all(self) -> dict[str, bool]:
        return {s.name: s.connect() for s in self.sensors}

    def disconnect_all(self) -> None:
        for s in self.sensors:
            s.disconnect()

    def ensure_connected(self) -> None:
        """Attempt reconnect for any sensor that is not healthy (or not connected)."""
        for s in self.sensors:
            if not s.connected:
                if s.connect():
                    logger.info("%s connected on demand", s.name)
            elif not s.is_healthy() and s.reconnect(max_attempts=2, backoff_base=0.5):
                logger.info("%s reconnected", s.name)

    def _ensure_healthy(self) -> None:
        """Connect sensors lazily so fresh managers work without explicit connect."""
        for s in self.sensors:
            if not s.connected:
                s.connect()

    # ── Reading ────────────────────────────────────────────────────────────

    def _filter_for(self, sensor: BaseSensor) -> MetricFilter:
        if sensor.name not in self._filters:
            self._filters[sensor.name] = MetricFilter(self.filter_config)
        return self._filters[sensor.name]

    def read_all(self) -> dict[str, Any]:
        """Read all sensors, applying filtering, and aggregate.

        Returns a dict with:
          - ``values``: merged metric values (later sensors override on conflict).
          - ``quality``: per-sensor quality scores.
          - ``ecg_samples``: ECG waveform from an ECG sensor if available.
          - ``device_status``: per-sensor health/status.
          - ``overall_quality``: mean sensor quality.
          - ``ts``: epoch timestamp.
        """
        merged: dict[str, float] = {}
        per_sensor_quality: dict[str, float] = {}
        device_status: dict[str, Any] = {}
        ecg: list[float] | None = None

        self._ensure_healthy()

        for sensor in self.sensors:
            reading = sensor.read()
            health = sensor.health()
            device_status[sensor.name] = health

            if reading.values:
                if self.enable_filtering:
                    mf = self._filter_for(sensor)
                    filtered, quality = mf.process(reading.values)
                else:
                    filtered, quality = dict(reading.values), reading.quality
                # Merge values (ECG sensor contributes no vitals).
                for k, v in filtered.items():
                    if k == "lead_off":
                        continue
                    merged[k] = v
                per_sensor_quality[sensor.name] = quality
                if reading.ecg_samples and ecg is None:
                    ecg = reading.ecg_samples
                if reading.extras.get("lead_off"):
                    merged["lead_off"] = 1.0

        overall_quality = (
            sum(per_sensor_quality.values()) / len(per_sensor_quality)
            if per_sensor_quality
            else 0.0
        )
        # If any sensor is offline/unhealthy, lower overall quality.
        if any(not s.is_healthy() for s in self.sensors):
            overall_quality = min(overall_quality, 0.2)

        # Derivations used downstream (if missing).
        if "systolic_bp" not in merged and "diastolic_bp" in merged:
            # Not expected from sensors; leave to caller.
            pass

        return {
            "values": merged,
            "quality": per_sensor_quality,
            "overall_quality": round(overall_quality, 4),
            "ecg_samples": ecg,
            "device_status": device_status,
            "timestamp": time.time(),
        }

    # ── Health ─────────────────────────────────────────────────────────────

    def health_all(self) -> dict[str, Any]:
        self._ensure_healthy()
        per_sensor = {s.name: s.health() for s in self.sensors}
        healthy = all(s.is_healthy() for s in self.sensors) if self.sensors else False
        return {
            "overall": healthy,
            "sensors": per_sensor,
            "mode": "hardware" if any(s.transport != "simulation" for s in self.sensors) else "simulation",
        }