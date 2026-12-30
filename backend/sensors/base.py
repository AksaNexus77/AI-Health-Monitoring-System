"""Pluggable sensor drivers for AI-HMS.

Every driver implements :class:`BaseSensor` with a uniform
``read() -> SensorReading`` / ``health()`` / ``calibrate()`` / ``reconnect()``
lifecycle. Hardware drivers degrade gracefully to simulation when libraries or
devices are unavailable (zero-hardware ``docker compose up``).

Trade-off note: one ABC with required ``read``/``health`` keeps the manager and
filtering simple; per-driver optional hooks (e.g. ``ecg_samples``) are returned
in the reading's ``extras`` rather than via abstract methods.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("AI-HMS.sensors.base")


@dataclass
class SensorReading:
    """A single sample from a sensor.

    Attributes:
        values: Named metric values (e.g. ``{"heart_rate": 72.0, "spo2": 98.0}``).
        quality: Signal-quality score in ``[0, 1]`` (1 = excellent).
        ecg_samples: Optional raw ECG waveform for ECG-capable sensors.
        timestamp: Unix epoch seconds.
        extras: Any additional driver-specific data (device status, etc.).
    """

    values: dict[str, float]
    quality: float = 1.0
    ecg_samples: list[float] | None = None
    timestamp: float = field(default_factory=time.time)
    extras: dict[str, Any] = field(default_factory=dict)


class BaseSensor(ABC):
    """Interface every sensor driver implements."""

    #: Human-readable sensor name (e.g. "max30100").
    name: str = "base"
    #: Transport type ("i2c", "spi", "onewire", "simulation").
    transport: str = "unknown"

    def __init__(self) -> None:
        self.connected: bool = False
        self._offline: bool = False
        self._last_read_at: float | None = None
        self._consecutive_failures: int = 0
        self._reconnect_attempts: int = 0
        self._calibrated: bool = False

    # ── Lifecycle ──────────────────────────────────────────────────────────

    def connect(self) -> bool:
        """Open the device connection. Returns True on success."""
        try:
            self._connect()
            self.connected = True
            self._consecutive_failures = 0
            logger.info("%s connected", self.name)
            return True
        except Exception as exc:  # pragma: no cover - hardware dependent
            logger.error("%s connect failed: %s", self.name, exc)
            self.connected = False
            return False

    @abstractmethod
    def _connect(self) -> None:
        """Open the underlying device/transport."""

    def disconnect(self) -> None:
        """Close the underlying device/transport."""
        try:
            self._disconnect()
        except Exception as exc:  # pragma: no cover - hardware dependent
            logger.warning("%s disconnect failed: %s", self.name, exc)
        finally:
            self.connected = False
            logger.info("%s disconnected", self.name)

    def _disconnect(self) -> None:  # noqa: B027 - optional hook, override when needed
        """Close the underlying device/transport."""
        ...

    def reconnect(self, max_attempts: int = 3, backoff_base: float = 1.0) -> bool:
        """Attempt to reconnect with exponential backoff."""
        for attempt in range(1, max_attempts + 1):
            if self.connect():
                self._reconnect_attempts = attempt
                return True
            delay = backoff_base * (2 ** (attempt - 1))
            logger.warning("%s reconnect attempt %d failed; sleeping %.1fs", self.name, attempt, delay)
            time.sleep(delay)
        return False

    def calibrate(self, **params: Any) -> bool:
        """Run a calibration routine. Returns True on success."""
        try:
            self._calibrate(**params)
            self._calibrated = True
            logger.info("%s calibrated", self.name)
            return True
        except Exception as exc:  # pragma: no cover - hardware dependent
            logger.error("%s calibration failed: %s", self.name, exc)
            return False

    def _calibrate(self, **params: Any) -> None:  # noqa: B027 - optional hook
        """Perform device calibration. Default: no-op."""
        ...

    # ── Read/health ────────────────────────────────────────────────────────

    @abstractmethod
    def _read_raw(self) -> SensorReading:
        """Read a raw sample (driver-specific)."""

    def read(self) -> SensorReading:
        """Read with health/reconnect handling. Returns a SensorReading."""
        if not self.connected and not self.connect():
            self._consecutive_failures += 1
            return self._failure_reading()
        try:
            reading = self._read_raw()
            self._last_read_at = time.time()
            self._consecutive_failures = 0
            # Reject implausible quality.
            if not (0.0 <= reading.quality <= 1.0):
                reading.quality = max(0.0, min(1.0, reading.quality))
            return reading
        except Exception as exc:
            self._consecutive_failures += 1
            logger.error("%s read failed (%d consecutive): %s", self.name, self._consecutive_failures, exc)
            if self._consecutive_failures >= 5:
                logger.warning("%s marking offline after repeated failures", self.name)
                self._offline = True
            return self._failure_reading()

    def _failure_reading(self) -> SensorReading:
        return SensorReading(values={}, quality=0.0, extras={"error": "read_failed", "offline": self._offline})

    def health(self) -> dict[str, Any]:
        """Return a health snapshot for monitoring/health checks."""
        return {
            "name": self.name,
            "transport": self.transport,
            "connected": self.connected,
            "offline": self._offline,
            "calibrated": self._calibrated,
            "last_read_at": self._last_read_at,
            "consecutive_failures": self._consecutive_failures,
            "reconnect_attempts": self._reconnect_attempts,
        }

    def is_healthy(self) -> bool:
        """True if connected and not in a persistent failure state."""
        return self.connected and not self._offline and self._consecutive_failures < 5

    # ── Shared helpers ─────────────────────────────────────────────────────

    @staticmethod
    def _clamp_quality(value: float) -> float:
        return max(0.0, min(1.0, value))


__all__ = ["BaseSensor", "SensorReading"]