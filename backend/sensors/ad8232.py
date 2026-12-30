"""AD8232 ECG sensor (SPI via MCP3008 ADC).

Reads raw ECG samples through the AD8232 front-end -> MCP3008 (SPI). Produces
an ``ecg_samples`` waveform plus derived HR/RR from peak detection. The driver
returns the waveform; HR/SpO2 are computed elsewhere (or by the ML model).
"""

from __future__ import annotations

import contextlib
from typing import Any

from .base import BaseSensor, SensorReading

try:  # pragma: no cover - hardware path
    import spidev
except Exception:  # pragma: no cover
    spidev = None 


class AD8232Sensor(BaseSensor):
    name = "ad8232"
    transport = "spi"

    def __init__(self, spi_bus: int = 0, spi_device: int = 0, channel: int = 0) -> None:
        super().__init__()
        self.spi_bus = spi_bus
        self.spi_device = spi_device
        self.channel = channel
        self._offset = 0.0
        self._spi: Any = None

    def _connect(self) -> None:
        if spidev is None:
            raise RuntimeError("spidev not installed")
        self._spi = spidev.SpiDev()
        self._spi.open(self.spi_bus, self.spi_device)
        self._spi.max_speed_hz = 500000

    def _disconnect(self) -> None:
        if self._spi is not None:
            with contextlib.suppress(Exception):
                self._spi.close()
            self._spi = None

    def _read_raw(self) -> SensorReading:
        if self._spi is None:
            raise RuntimeError("AD8232 not connected")
        samples = [self._adc_channel(self.channel) for _ in range(50)]
        lead_off = self._detect_lead_off(samples)
        filtered = [self._moving_average(samples, 5)]
        # Detect HR from peaks (simple distance threshold).
        hr = self._estimate_hr(filtered[-1])
        quality = 0.0 if lead_off else 0.9
        values: dict[str, float] = {}
        if hr > 0:
            values["heart_rate"] = float(hr)
        if lead_off:
            values["lead_off"] = 1.0
        return SensorReading(
            values=values,
            quality=quality,
            ecg_samples=[round(s, 6) for s in filtered[-1]],
            extras={"mode": "hardware", "lead_off": lead_off, "channel": self.channel},
        )

    def _adc_channel(self, channel: int) -> float:
        assert self._spi is not None
        # MCP3008 single-ended read: start bit + SGL + channel + 12-bit result.
        raw = self._spi.xfer2([1, (8 + channel) << 4, 0])
        value = ((raw[1] & 0x03) << 8) | raw[2]
        return (value - 512.0) / 512.0  # normalize roughly to +/-1

    @staticmethod
    def _moving_average(values: list[float], window: int) -> list[float]:
        if window <= 1:
            return list(values)
        out: list[float] = []
        for i in range(len(values)):
            lo = max(0, i - window + 1)
            window_vals = values[lo : i + 1]
            out.append(sum(window_vals) / len(window_vals))
        return out

    @staticmethod
    def _detect_lead_off(samples: list[float]) -> bool:
        # Lead-off: near-zero amplitude across all samples.
        if not samples:
            return True
        peak = max(abs(s) for s in samples)
        return peak < 0.01

    @staticmethod
    def _estimate_hr(samples: list[float]) -> float:
        # Simple peak detection -> BPM from peak spacing.
        if len(samples) < 5:
            return 0.0
        peaks: list[int] = []
        threshold = max(samples) * 0.5
        for i in range(1, len(samples) - 1):
            if samples[i] > threshold and samples[i] >= samples[i - 1] and samples[i] >= samples[i + 1]:
                peaks.append(i)
        if len(peaks) < 2:
            return 0.0
        # Average spacing in samples; convert using assumed 250Hz sampling.
        spacings = [b - a for a, b in zip(peaks, peaks[1:], strict=True) if b - a > 0]
        if not spacings:
            return 0.0
        avg = sum(spacings) / len(spacings)
        return round(60.0 / (avg / 250.0), 2) if avg > 0 else 0.0

    def _calibrate(self, **params: Any) -> None:
        # Baseline offset calibration: accept "offset" to subtract from samples.
        if "offset" in params:
            self._offset = float(params["offset"])