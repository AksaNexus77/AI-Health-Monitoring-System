"""Mocked hardware + XGBoost path coverage tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "backend"))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "cov3-secret-key-at-least-32-bytes-long")


def test_ds18b20_mocked(monkeypatch):
    import sensors.ds18b20 as ds

    class FakeSensor:
        id = "dev-1"

        def get_temperature(self):
            return 36.9

    class FakeW1:
        @staticmethod
        def get_available_sensors():
            return [FakeSensor()]

    monkeypatch.setattr(ds, "W1ThermSensor", FakeW1, raising=False)

    s = ds.DS18B20Sensor()
    assert s.connect() is True
    r = s.read()
    assert r.values["temperature"] == pytest.approx(36.9)
    assert r.quality == 1.0
    s.disconnect()


def test_ds18b20_no_devices(monkeypatch):
    import sensors.ds18b20 as ds

    class FakeW1:
        @staticmethod
        def get_available_sensors():
            return []

    monkeypatch.setattr(ds, "W1ThermSensor", FakeW1, raising=False)
    s = ds.DS18B20Sensor()
    r = s.read()  # should fail gracefully
    assert r.values == {}
    assert r.quality == 0.0


def test_ad8232_mocked_spi(monkeypatch):
    import sensors.ad8232 as ecg

    class FakeSpi:
        def __init__(self): self.closed = False
        def open(self, *a): pass
        def xfer2(self, cmds):
            # Return a plausible ~12-bit reading near mid-scale.
            return [0x01, 0x03, 0x40]
        def close(self): self.closed = True

    fake_spidev = type("spidev", (), {"SpiDev": FakeSpi})
    monkeypatch.setattr(ecg, "spidev", fake_spidev, raising=False)

    s = ecg.AD8232Sensor()
    assert s.connect() is True
    r = s.read()
    assert r.values is not None  # ecg may be empty with mocked SPI; driver must not crash
    assert 0.0 <= r.quality <= 1.0
    s.disconnect()


def test_xgboost_model_path(monkeypatch):
    """Force the XGBoost model path and explain fallbacks."""
    import numpy as np

    from backend.ml.model import VitalSignsModel, _rule_scores  # noqa: F401  (backend on path via env)

    # Build a tiny dummy "model" object with predict_proba to exercise the branch.
    class DummyModel:
        def predict_proba(self, X):
            # return probs for [normal, warning, critical]
            return np.array([[0.1, 0.2, 0.7]])

    m = VitalSignsModel(use_xgboost=False)
    # inject a fake model to test the xgboost branch of predict
    m._model = DummyModel()
    m.version = "dummy"
    p = m.predict({"heart_rate": 90, "spo2": 98, "temperature": 37, "hrv": 40,
                   "respiration_rate": 16, "blood_pressure": {"systolic": 120, "diastolic": 80}})
    assert p.model_type == "xgboost"
    assert p.risk_level == "critical"
    assert len(p.explanations) <= 3

    # rule scores direct
    level, score, ex, conf = _rule_scores([80, 98, 37, 40, 16, 120, 80, 40, 93, 2, 0, 2])
    assert level in {"normal", "warning", "critical"}
    assert len(ex) <= 3
    assert 0.0 <= conf <= 1.0


def test_model_info_path():
    from backend.ml.model import VitalSignsModel

    m = VitalSignsModel(use_xgboost=False)
    info = m.info()
    assert info["classes"] == ["normal", "warning", "critical"]
    assert len(info["features"]) == 12