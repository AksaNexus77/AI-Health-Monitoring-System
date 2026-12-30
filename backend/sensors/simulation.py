"""Simulation sensor: realistic vitals with no hardware.

Used by default for dev/test and by ``docker compose up`` so the stack runs with
zero hardware. Values follow sinusoidal trends plus noise, with occasional
spikes to exercise alert/drift paths. ECG waveform is synthesized from an HR
estimate.
"""

from __future__ import annotations

import math
import random
from typing import Any

from .base import BaseSensor, SensorReading


class SimulationSensor(BaseSensor):
    """Deterministic-ish simulated 3-axis vitals + ECG."""

    name = "simulation"
    transport = "simulation"

    def __init__(
        self,
        *,
        hr_base: float = 72.0,
        spo2_base: float = 98.0,
        temp_base: float = 36.8,
        seed: int | None = None,
    ) -> None:
        super().__init__()
        self.hr_base = hr_base
        self.spo2_base = spo2_base
        self.temp_base = temp_base
        self._rng = random.Random(seed)
        self._phase = 0.0
        self._connected = True

    def _connect(self) -> None:
        self._connected = True

    def _disconnect(self) -> None:
        self._connected = False

    def _calibrate(self, **params: Any) -> None:
        # Nothing to calibrate; accept offsets if provided.
        if "hr_offset" in params:
            self.hr_base += float(params["hr_offset"])

    def _read_raw(self) -> SensorReading:
        self._phase += 0.15
        hr = self.hr_base + 8 * math.sin(self._phase) + self._rng.gauss(0, 1.5)
        spo2 = self.spo2_base + 0.4 * math.sin(self._phase * 0.3) + self._rng.gauss(0, 0.15)
        temp = self.temp_base + 0.02 * math.sin(self._phase * 0.05) + self._rng.gauss(0, 0.02)
        # Derive BP roughly from HR (Windkessel-ish) to stay realistic.
        sys_p = 118 + 0.5 * (hr - 72) + self._rng.gauss(0, 2)
        dia_p = 76 + 0.3 * (hr - 72) + self._rng.gauss(0, 1.5)
        resp = 14 + self._rng.gauss(0, 0.6)
        hrv = max(5.0, 40 + 5 * math.sin(self._phase * 0.2) + self._rng.gauss(0, 2))

        # Quality: occasional dips to simulate sensor noise/lead-off.
        quality = 0.98
        if self._rng.random() < 0.01:
            quality = 0.4  # momentary artifact
        if self._rng.random() < 0.005:
            quality = 0.0  # lead-off

        ecg = self._simulate_ecg(hr, n=50)

        return SensorReading(
            values={
                "heart_rate": round(hr, 2),
                "spo2": round(spo2, 2),
                "temperature": round(temp, 4),
                "hrv": round(hrv, 2),
                "respiration_rate": round(resp, 2),
                "systolic_bp": round(sys_p, 2),
                "diastolic_bp": round(dia_p, 2),
            },
            quality=quality,
            ecg_samples=ecg,
            extras={"mode": "simulation", "read_count": getattr(self, "_reads", 0) + 1},
        )

    def _simulate_ecg(self, hr: float, n: int = 50) -> list[float]:
        """Synthesize a simple ECG-like waveform (seconds-scale)."""
        period = 60.0 / max(hr, 1.0)
        samples: list[float] = []
        for i in range(n):
            t = (i / n) * period
            # P, QRS, T crude approximation.
            p = 0.1 * math.exp(-((t - 0.15) ** 2) / (2 * 0.02 ** 2))
            qrs = -0.15 * math.exp(-((t - 0.25) ** 2) / (2 * 0.008 ** 2)) + 1.0 * math.exp(-((t - 0.3) ** 2) / (2 * 0.01 ** 2)) - 0.15 * math.exp(-((t - 0.35) ** 2) / (2 * 0.008 ** 2))
            t_wave = 0.25 * math.exp(-((t - 0.45) ** 2) / (2 * 0.05 ** 2))
            samples.append(round(p + qrs + t_wave, 6))
        return samples