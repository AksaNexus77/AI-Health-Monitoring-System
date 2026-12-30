"""MAX30102 pulse-oximetry sensor (I2C, higher sample rate than MAX30100).

Drop-in replacement driver with the same interface; uses the MAX30102 register
map (spo2/HR with FIFO at up to 100 SPS). Falls back gracefully when absent.
"""

from __future__ import annotations

from .base import SensorReading
from .max30100 import MAX30100Sensor

try:  # pragma: no cover - hardware path
    import smbus2
except Exception:  # pragma: no cover
    smbus2 = None 


class MAX30102Sensor(MAX30100Sensor):
    """MAX30102 variant: same I2C addr/registers, different config word."""

    name = "max30102"
    REG_CONFIG = 0x09

    def _connect(self) -> None:
        if smbus2 is None:
            raise RuntimeError("smbus2 not installed")
        self._bus = smbus2.SMBus(1)
        self._bus.write_byte_data(self.address, 0x01, 0x03)  # enable
        # MAX30102 config: 100 SPS, 18 samples, LED mode HR+SpO2.
        self._bus.write_byte_data(self.address, self.REG_CONFIG, 0x0F)

    def _read_raw(self) -> SensorReading:
        # Reuse the parent's ratio logic but with MAX30102 FIFO layout.
        fifo = self._bus.read_i2c_block_data(self.address, 0x04, 3)
        ir = (fifo[0] << 2) | (fifo[1] >> 6)
        red = ((fifo[1] & 0x3F) << 4) | (fifo[2] >> 4)
        hr, spo2 = self._raw_to_hr_spo2(red, ir)
        amplitude = abs(ir - red) / max(ir, 1)
        quality = max(0.0, min(1.0, min(1.0, amplitude / 0.3)))
        return SensorReading(
            values={"heart_rate": float(hr), "spo2": float(spo2)},
            quality=round(quality, 4),
            extras={"mode": "hardware", "part": "max30102", "ir": ir, "red": red},
        )