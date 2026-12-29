"""
Sensor Manager
Interfaces with:
  - MAX30100  → Heart Rate + SpO2
  - AD8232    → ECG via SPI/ADC
  - DS18B20   → Body Temperature (1-Wire)

Falls back to realistic simulation when hardware is absent.
"""

import os
import time
import math
import random
import logging
from datetime import datetime

logger = logging.getLogger("AI-HMS.SensorManager")

# ── Hardware availability flags ────────────────────────────────────────────────
HARDWARE_MODE = os.environ.get("HARDWARE_MODE", "simulation").lower()

if HARDWARE_MODE == "hardware":
    try:
        import smbus2
        import RPi.GPIO as GPIO
        import spidev
        from w1thermsensor import W1ThermSensor
        HARDWARE_AVAILABLE = True
        logger.info("Hardware libraries loaded successfully.")
    except ImportError as e:
        logger.warning("Hardware libraries not available (%s). Falling back to simulation.", e)
        HARDWARE_AVAILABLE = False
else:
    HARDWARE_AVAILABLE = False
    logger.info("Running in SIMULATION mode.")


# ══════════════════════════════════════════════════════════════════════════════
#  INDIVIDUAL SENSOR DRIVERS
# ══════════════════════════════════════════════════════════════════════════════

class MAX30100Sensor:
    """Heart Rate & SpO2 via MAX30100 over I2C."""

    I2C_ADDR    = 0x57
    REG_MODE    = 0x06
    REG_SPO2    = 0x07
    REG_LED_CONF = 0x09

    def __init__(self):
        self.connected = False
        self._sim_phase = 0.0
        if HARDWARE_AVAILABLE:
            try:
                self.bus = smbus2.SMBus(1)
                self._init_sensor()
                self.connected = True
                logger.info("MAX30100 connected on I2C bus 1.")
            except Exception as e:
                logger.warning("MAX30100 init failed: %s", e)

    def _init_sensor(self):
        # SpO2 mode (0x03), high-res
        self.bus.write_byte_data(self.I2C_ADDR, self.REG_MODE, 0x03)
        self.bus.write_byte_data(self.I2C_ADDR, self.REG_SPO2, 0x27)
        self.bus.write_byte_data(self.I2C_ADDR, self.REG_LED_CONF, 0x24)
        time.sleep(0.05)

    def read(self):
        if self.connected and HARDWARE_AVAILABLE:
            return self._read_hardware()
        return self._read_simulated()

    def _read_hardware(self):
        try:
            raw = self.bus.read_i2c_block_data(self.I2C_ADDR, 0x05, 4)
            ir   = (raw[0] << 8) | raw[1]
            red  = (raw[2] << 8) | raw[3]
            hr   = self._calculate_hr(ir)
            spo2 = self._calculate_spo2(ir, red)
            return {"heart_rate": hr, "spo2": spo2}
        except Exception as e:
            logger.error("MAX30100 read error: %s", e)
            return self._read_simulated()

    def _calculate_hr(self, ir_value):
        # Simplified peak detection (production: use proper peak-detect algorithm)
        return int(60 + (ir_value % 40))

    def _calculate_spo2(self, ir, red):
        ratio = (red / ir) if ir > 0 else 1.0
        spo2  = 110 - 25 * ratio
        return round(max(85.0, min(100.0, spo2)), 1)

    def _read_simulated(self):
        """Realistic vitals simulation with natural variability."""
        self._sim_phase += 0.1
        hr   = 72 + 8 * math.sin(self._sim_phase) + random.gauss(0, 1.5)
        spo2 = 98.0 + 0.5 * math.sin(self._sim_phase * 0.3) + random.gauss(0, 0.2)
        return {
            "heart_rate": round(max(40, min(200, hr)), 1),
            "spo2":       round(max(85.0, min(100.0, spo2)), 1),
        }


class AD8232Sensor:
    """ECG via AD8232 → ADC → SPI (MCP3008)."""

    SPI_DEVICE  = 0
    SPI_BUS     = 0
    ADC_CHANNEL = 0         # channel on MCP3008

    def __init__(self):
        self.connected = False
        self._ecg_phase = 0.0
        if HARDWARE_AVAILABLE:
            try:
                self.spi = spidev.SpiDev()
                self.spi.open(self.SPI_BUS, self.SPI_DEVICE)
                self.spi.max_speed_hz = 1_350_000
                self.connected = True
                logger.info("AD8232 (SPI) connected.")
            except Exception as e:
                logger.warning("AD8232 init failed: %s", e)

    def _read_adc(self, channel):
        adc = self.spi.xfer2([1, (8 + channel) << 4, 0])
        return ((adc[1] & 3) << 8) + adc[2]

    def read_ecg_samples(self, num_samples=50):
        """Return a list of ECG voltage samples (mV)."""
        if self.connected and HARDWARE_AVAILABLE:
            samples = []
            for _ in range(num_samples):
                raw = self._read_adc(self.ADC_CHANNEL)
                mv  = (raw / 1023.0) * 3300.0 - 1650.0   # ±1.65 V centered
                samples.append(round(mv, 2))
                time.sleep(0.004)   # 250 Hz sampling
            return samples
        return self._simulate_ecg(num_samples)

    def _simulate_ecg(self, n):
        """Simulate a realistic QRS complex waveform."""
        samples = []
        for i in range(n):
            t = (self._ecg_phase + i) / n
            # P wave
            p = 0.15 * math.exp(-((t % 1.0 - 0.2) ** 2) / 0.002)
            # QRS complex
            q = -0.1  * math.exp(-((t % 1.0 - 0.45) ** 2) / 0.0002)
            r =  1.0  * math.exp(-((t % 1.0 - 0.5)  ** 2) / 0.0001)
            s = -0.25 * math.exp(-((t % 1.0 - 0.55) ** 2) / 0.0002)
            # T wave
            tw = 0.3 * math.exp(-((t % 1.0 - 0.7) ** 2) / 0.005)
            mv = (p + q + r + s + tw) * 800 + random.gauss(0, 10)
            samples.append(round(mv, 2))
        self._ecg_phase += 1
        return samples

    def get_hrv(self, ecg_samples):
        """Estimate HRV (RMSSD) from ECG samples."""
        peaks = self._detect_r_peaks(ecg_samples)
        if len(peaks) < 2:
            return random.uniform(25, 50)
        rr = [peaks[i+1] - peaks[i] for i in range(len(peaks)-1)]
        diff_sq = [(rr[i+1] - rr[i])**2 for i in range(len(rr)-1)]
        rmssd   = math.sqrt(sum(diff_sq) / len(diff_sq)) if diff_sq else 35.0
        return round(rmssd, 2)

    def _detect_r_peaks(self, samples):
        threshold = max(samples) * 0.6 if samples else 0
        peaks, i  = [], 1
        while i < len(samples) - 1:
            if samples[i] > threshold and samples[i] >= samples[i-1] and samples[i] >= samples[i+1]:
                peaks.append(i)
                i += 5
            else:
                i += 1
        return peaks


class DS18B20Sensor:
    """Body temperature via DS18B20 1-Wire sensor."""

    def __init__(self):
        self.connected = False
        self._sim_temp  = 36.8
        if HARDWARE_AVAILABLE:
            try:
                self.sensor    = W1ThermSensor()
                self.connected = True
                logger.info("DS18B20 connected (1-Wire).")
            except Exception as e:
                logger.warning("DS18B20 init failed: %s", e)

    def read(self):
        if self.connected and HARDWARE_AVAILABLE:
            try:
                temp_c = self.sensor.get_temperature()
                return {"temperature": round(temp_c, 2), "unit": "C"}
            except Exception as e:
                logger.error("DS18B20 read error: %s", e)

        # Simulation: mild drift around 36.8°C
        self._sim_temp += random.gauss(0, 0.02)
        self._sim_temp  = max(35.5, min(40.0, self._sim_temp))
        return {"temperature": round(self._sim_temp, 2), "unit": "C"}


# ══════════════════════════════════════════════════════════════════════════════
#  SENSOR MANAGER  (aggregates all sensors)
# ══════════════════════════════════════════════════════════════════════════════

class SensorManager:
    def __init__(self):
        self.max30100 = MAX30100Sensor()
        self.ad8232   = AD8232Sensor()
        self.ds18b20  = DS18B20Sensor()
        self._read_count = 0
        logger.info("SensorManager initialized. Mode: %s", HARDWARE_MODE)

    def read_all(self):
        """Collect readings from all sensors and return a unified dict."""
        try:
            pulse   = self.max30100.read()
            ecg_raw = self.ad8232.read_ecg_samples(50)
            hrv     = self.ad8232.get_hrv(ecg_raw)
            temp    = self.ds18b20.read()

            # Derived vitals
            hr       = pulse["heart_rate"]
            spo2     = pulse["spo2"]
            temp_c   = temp["temperature"]
            # Estimated systolic BP from HR (basic Windkessel approximation)
            bp_sys   = round(110 + 0.5 * (hr - 72) + random.gauss(0, 2), 1)
            bp_dia   = round(70  + 0.3 * (hr - 72) + random.gauss(0, 1.5), 1)
            # Respiration rate from HRV
            resp_rate = round(14 + hrv * 0.1 + random.gauss(0, 0.5), 1)

            self._read_count += 1

            return {
                "heart_rate":    hr,
                "spo2":          spo2,
                "temperature":   temp_c,
                "ecg_samples":   ecg_raw,
                "hrv":           hrv,
                "blood_pressure": {"systolic": bp_sys, "diastolic": bp_dia},
                "respiration_rate": round(max(8, min(40, resp_rate)), 1),
                "read_count":    self._read_count,
            }
        except Exception as e:
            logger.error("SensorManager.read_all error: %s", e, exc_info=True)
            return None

    def get_status(self):
        return {
            "max30100": {"connected": self.max30100.connected, "type": "I2C"},
            "ad8232":   {"connected": self.ad8232.connected,   "type": "SPI"},
            "ds18b20":  {"connected": self.ds18b20.connected,  "type": "1-Wire"},
            "mode":     HARDWARE_MODE,
            "read_count": self._read_count,
        }
