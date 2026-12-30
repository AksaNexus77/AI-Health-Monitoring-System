"""Sensor tests: drivers (mocked hardware), filtering, manager health/recovery."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from sensors.base import BaseSensor, SensorReading  # noqa: E402
from sensors.filtering import FilterConfig, MetricFilter  # noqa: E402
from sensors.manager import SensorManager  # noqa: E402
from sensors.simulation import SimulationSensor  # noqa: E402


class FakeSensor(BaseSensor):
    """A sensor with injectable values and failure behaviour."""

    name = "fake"
    transport = "test"

    def __init__(self, values: dict[str, float], fail_times: int = 0, quality: float = 1.0):
        super().__init__()
        self.values = values
        self.fail_times = fail_times
        self.quality = quality
        self.calls = 0

    def _connect(self) -> None:
        self.connected = True

    def _disconnect(self) -> None:
        self.connected = False

    def _read_raw(self) -> SensorReading:
        self.calls += 1
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("simulated read failure")
        return SensorReading(values=dict(self.values), quality=self.quality)


def test_base_sensor_requires_subclass():
    with pytest.raises(TypeError):
        BaseSensor()  # type: ignore[abstract]


def test_simulation_read_returns_values_and_ecg():
    s = SimulationSensor(seed=42)
    assert s.connect()
    r = s.read()
    assert r.values["heart_rate"] > 0
    assert 0 <= r.quality <= 1
    assert r.ecg_samples is not None
    assert len(r.ecg_samples) == 50


def test_simulation_health():
    s = SimulationSensor()
    s.connect()
    h = s.health()
    assert h["connected"] is True
    assert s.is_healthy() is True


def test_filter_moving_average_and_outlier():
    mf = MetricFilter(FilterConfig(window=5, outlier_std_mult=4.0))
    # Stable series.
    filtered, quality = mf.process({"heart_rate": 72.0})
    for _ in range(5):
        filtered, quality = mf.process({"heart_rate": 72.0})
    assert filtered["heart_rate"] == pytest.approx(72.0)
    # Introduce a spike; should be rejected/attenuated.
    filtered2, _ = mf.process({"heart_rate": 500.0})
    assert filtered2["heart_rate"] < 200  # not the raw spike


def test_filter_quality_degrades_with_noise():
    mf = MetricFilter(FilterConfig(window=5))
    _, q_stable = mf.process({"x": 10.0})
    for _ in range(10):
        _, q_stable = mf.process({"x": 10.0})
    mf2 = MetricFilter(FilterConfig(window=5))
    _, q_noisy = mf2.process({"x": 10.0})
    for i in range(10):
        _, q_noisy = mf2.process({"x": 10.0 + (i % 2 * 20)})  # high variability
    assert q_stable > q_noisy


def test_manager_read_all_merges_and_reports_quality():
    sim = SimulationSensor(seed=1)
    fake = FakeSensor({"spo2": 99.0}, quality=0.9)
    mgr = SensorManager([sim, fake])
    out = mgr.read_all()
    assert "heart_rate" in out["values"]
    assert out["values"]["spo2"] == 99.0
    assert set(out["quality"]) == {"simulation", "fake"}
    assert 0 <= out["overall_quality"] <= 1
    assert out["ecg_samples"] is not None


def test_manager_reconnects_failed_sensor():
    failing = FakeSensor({"heart_rate": 70.0}, fail_times=1)
    mgr = SensorManager([failing])
    # First read fails -> no values for that sensor this round.
    out = mgr.read_all()
    assert "fake" not in out["quality"] or out["quality"]["fake"] == 0.0
    # After the failure counter, ensure_connected reconnects and the next read
    # yields values again.
    failing.fail_times = 0
    mgr.ensure_connected()
    out2 = mgr.read_all()
    assert "heart_rate" in out2["values"]


def test_manager_health_all_simulation_mode():
    mgr = SensorManager([SimulationSensor()])
    h = mgr.health_all()
    assert h["overall"] is True
    assert h["mode"] == "simulation"


def test_factory_simulation_default():
    from sensors import make_sensor

    assert isinstance(make_sensor("simulation"), SimulationSensor)
    assert isinstance(make_sensor("unknown_thing"), SimulationSensor)