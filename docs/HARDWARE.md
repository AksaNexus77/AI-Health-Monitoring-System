# Hardware (edge sensors)

Supported drivers (pluggable via `backend/sensors/`). All implement the
`BaseSensor` interface: `connect`, `read`, `health`, `calibrate`, `reconnect`.
When hardware is absent, the system falls back to `SimulationSensor` so
`docker compose up` runs with zero hardware.

| Driver | Interface | Measures | Notes |
|--------|----------|----------|-------|
| `MAX30100Sensor` | I2C 0x57 | Heart rate + SpO2 | MAX30100 pulse ox |
| `MAX30102Sensor` | I2C | Heart rate + SpO2 | MAX30102 variant, higher sample rate |
| `AD8232Sensor` | SPI (via MCP3008) | ECG waveform + derived HR | Lead-off detection |
| `DS18B20Sensor` | 1-Wire | Body temperature | Multi-device by index |
| `SimulationSensor` | in-process | All vitals + synthetic ECG | Zero-hardware / dev / CI |

## Setup (Raspberry Pi)
```bash
sudo python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
sudo python scripts/setup_hardware.py --install-deps   # if present / as needed
sudo reboot   # 1-Wire activation
```

- I2C: enable in `raspi-config` → Interface → I2C. MAX30100/102 at 0x57.
- SPI: enable SPI; wire AD8232 → MCP3008 (SPI0).
- 1-Wire: enable `w1-gpio`; DS18B20 on GPIO4 bus.

## Signal-quality filtering
`backend/sensors/filtering.py` applies a moving average and outlier rejection
(outliers beyond `outlier_std_mult` std devs) per metric, and produces a
per-sensor quality score (0..1) stored on each reading. Low quality/lead-off is
surfaced in the UI and can feed alerts.

## Calibration
- AD8232: baseline offset calibration (pass `offset`).
- MAX301xx: LED current config (via `led_current` param) / vendor algorithms.
- DS18B20: set resolution (9–12-bit); no offset calibration typically.

## Thresholds
See `backend/ml/features.py::DEFAULT_THRESHOLDS` and
`backend/ml/model.py::RULE_BOUNDS`. Override in the alert rules UI/DB and via
env defaults (`ALERT_*`). Documented here for operators:

- Heart rate: warning <60 or >100; critical <40 or >150
- SpO2: warning <95; critical <88
- Temperature: warning >37.5 or <36.1; critical >39.5 or <35.0
- Systolic BP: warning >140 or <90; critical >180 or <70
- Respiration: warning >20 or <12; critical >30 or <8

## Verification without hardware
```bash
python -m pytest tests/test_sensors.py -q   # mocked hardware + simulation
python -c "from sensors.simulation import SimulationSensor; print(SimulationSensor(seed=1).read().values)"
```

## Troubleshooting
- No data: check `HARDWARE_MODE`, device presence (`i2cdetect -y 1`, `ls /sys/bus/w1/devices`), permissions (i2c/SPI groups).
- Intermittent reads: check signal quality (lead-off / motion); adjust `MOVING_AVG_WINDOW`/`OUTLIER_STD_MULT`.
- ECG flatline: verify AD8232 electrode/lead-off and MCP3008 SPI wiring.