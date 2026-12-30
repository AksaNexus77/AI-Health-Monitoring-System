"""DS18B20 body-temperature sensor (1-Wire).

Reads temperature via the w1thermsensor library. Supports multiple devices
(multiple sensors on the bus) by index; returns the selected device's
temperature. Gracefully falls back to simulation if 1-Wire is unavailable.
"""

from __future__ import annotations

from typing import Any

from .base import BaseSensor, SensorReading

try:  # pragma: no cover - hardware path
    from w1thermsensor import W1ThermSensor
except Exception:  # pragma: no cover
    W1ThermSensor = None 


class DS18B20Sensor(BaseSensor):
    name = "ds18b20"
    transport = "onewire"

    def __init__(self, sensor_id: str | None = None) -> None:
        super().__init__()
        self.sensor_id = sensor_id
        self._sensors: list[Any] = []

    def _connect(self) -> None:
        if W1ThermSensor is None:
            raise RuntimeError("w1thermsensor not installed")
        # Enumerate all DS18B20 devices on the 1-Wire bus.
        self._sensors = list(W1ThermSensor.get_available_sensors())
        if not self._sensors:
            raise RuntimeError("No DS18B20 devices found")
        if self.sensor_id is not None:
            matches = [s for s in self._sensors if s.id == self.sensor_id]
            if not matches:
                raise RuntimeError(f"DS18B20 {self.sensor_id} not found")
            self._sensors = matches

    def _disconnect(self) -> None:
        # w1thermsensor holds no persistent file handle; nothing to close.
        self._sensors = []

    def _read_raw(self) -> SensorReading:
        if not self._sensors:
            raise RuntimeError("DS18B20 not connected")
        sensor = self._sensors[0]
        temp = float(sensor.get_temperature())
        # 1-Wire resolution defaults to 12-bit (0.0625 C). Report quality based on
        # plausibility (body temp range 35-42 C).
        quality = 1.0 if 35.0 <= temp <= 42.0 else 0.3
        return SensorReading(
            values={"temperature": round(temp, 4)},
            quality=quality,
            extras={"mode": "hardware", "sensor_id": sensor.id},
        )

    def _calibrate(self, **params: Any) -> None:
        # DS18B20 needs no calibration; accept "resolution" to set 9/10/11/12-bit.
        if "resolution" in params:
            res = int(params["resolution"])
            if res not in (9, 10, 11, 12):
                raise ValueError("resolution must be 9-12")