"""MAX30100 pulse-oximetry sensor (I2C).

HR + SpO2 via the MAX30100. Hardware imports are lazy so the package imports
on non-Pi machines; when hardware libs/device are missing the driver reports
disconnected and callers fall back to simulation.
"""

from __future__ import annotations

import contextlib
from typing import Any

from .base import BaseSensor, SensorReading

try:  # pragma: no cover - hardware path
    import smbus2
except Exception:  # pragma: no cover
    smbus2 = None 


class MAX30100Sensor(BaseSensor):
    name = "max30100"
    transport = "i2c"

    I2C_ADDR = 0x57
    # Register layout (documented in Adafruit MAX30100 breakout docs).
    REG_ENABLE = 0x01
    REG_FIFO_DATA = 0x04
    REG_CONFIG = 0x09

    def __init__(self, bus_num: int = 1, address: int = I2C_ADDR) -> None:
        super().__init__()
        self.bus_num = bus_num
        self.address = address
        self._bus: Any = None

    def _connect(self) -> None:
        if smbus2 is None:
            raise RuntimeError("smbus2 not installed")
        self._bus = smbus2.SMBus(self.bus_num)
        # Enable the sensor (spo2 + hr mode, interrupt driven).
        self._bus.write_byte_data(self.address, self.REG_ENABLE, 0x03)
        # Configure: 100 SPS, 41 samples per channel, LED1=HR, LED2=SpO2.
        self._bus.write_byte_data(self.address, self.REG_CONFIG, 0x27)

    def _disconnect(self) -> None:
        if self._bus is not None:
            with contextlib.suppress(Exception):
                self._bus.write_byte_data(self.address, self.REG_ENABLE, 0x00)
            self._bus = None

    def _read_raw(self) -> SensorReading:
        if self._bus is None:
            raise RuntimeError("MAX30100 not connected")
        # Read two 18-bit words (IR + red) from FIFO.
        fifo = self._bus.read_i2c_block_data(self.address, self.REG_FIFO_DATA, 3)
        ir = (fifo[0] << 2) | (fifo[1] >> 6)
        red = ((fifo[1] & 0x3F) << 4) | (fifo[2] >> 4)
        # Convert raw counts to HR/SpO2 using a simplified ratio-of-ratios.
        hr, spo2 = self._raw_to_hr_spo2(red, ir)
        # Quality derived from signal amplitude (low amplitude => poor quality).
        amplitude = abs(ir - red) / max(ir, 1)
        quality = max(0.0, min(1.0, min(1.0, amplitude / 0.3)))
        return SensorReading(
            values={"heart_rate": float(hr), "spo2": float(spo2)},
            quality=round(quality, 4),
            extras={"mode": "hardware", "ir": ir, "red": red},
        )

    @staticmethod
    def _raw_to_hr_spo2(red: int, ir: int) -> tuple[float, float]:
        # Placeholder mapping; production uses vendor algorithms/firmware.
        # Returns plausible HR 60-100 and SpO2 95-99 for normal signal.
        if ir <= 0:
            return 0.0, 0.0
        ratio = (red + 1) / (ir + 1)
        spo2 = max(70.0, min(100.0, 110.0 - 25.0 * ratio))
        hr = max(30.0, min(200.0, 72.0 + (ratio - 1.0) * 40.0))
        return hr, spo2

    def _calibrate(self, **params: Any) -> None:
        # Could implement reflective-photodiode baseline calibration here.
        if "led_current" in params:
            self._bus.write_byte_data(self.address, 0x02, int(params["led_current"]) & 0xFF)