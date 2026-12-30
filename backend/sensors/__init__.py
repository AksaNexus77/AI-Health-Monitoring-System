"""Sensor drivers and signal filtering for AI-HMS.

Public API:
- ``BaseSensor`` / ``SensorReading`` (base)
- ``MAX30100Sensor``, ``MAX30102Sensor`` (pulse oxymetry, I2C)
- ``AD8232Sensor`` (ECG via SPI, waveform + HR)
- ``DS18B20Sensor`` (temperature, 1-Wire)
- ``SimulationSensor`` (zero-hardware)
- ``SensorManager`` (composition, health, recovery)
- ``SensorFilter`` / ``MetricFilter`` (moving avg + outlier rejection)
"""

from __future__ import annotations

from .base import BaseSensor, SensorReading
from .filtering import FilterConfig, MetricFilter, SensorFilter
from .manager import SensorManager
from .simulation import SimulationSensor

__all__ = [
    "BaseSensor",
    "SensorReading",
    "SensorManager",
    "FilterConfig",
    "MetricFilter",
    "SensorFilter",
    "SimulationSensor",
]


def make_sensor(kind: str, **kwargs: object) -> BaseSensor:
    """Factory returning a sensor instance by name.

    Supported: ``max30100``, ``max30102``, ``ad8232``, ``ds18b20``,
    ``simulation`` (alias ``sim``).
    """
    kind = (kind or "simulation").lower()
    if kind in {"max30100"}:
        from .max30100 import MAX30100Sensor

        return MAX30100Sensor(**kwargs)  # type: ignore[arg-type]
    if kind in {"max30102"}:
        from .max30102 import MAX30102Sensor

        return MAX30102Sensor(**kwargs)  # type: ignore[arg-type]
    if kind in {"ad8232", "ecg"}:
        from .ad8232 import AD8232Sensor

        return AD8232Sensor(**kwargs)  # type: ignore[arg-type]
    if kind in {"ds18b20", "temp"}:
        from .ds18b20 import DS18B20Sensor

        return DS18B20Sensor(**kwargs)  # type: ignore[arg-type]
    # default / simulation
    return SimulationSensor(**kwargs)  # type: ignore[arg-type]


__all__ += ["make_sensor"]