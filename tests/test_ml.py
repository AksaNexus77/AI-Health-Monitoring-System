"""ML tests: features, model predict (rule + xgboost), SHAP, drift, registry."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


@pytest.fixture(autouse=True)
def _ml_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("JWT_SECRET_KEY", "ml-test-secret-key-at-least-32-bytes-long")


def _setup_db():
    import backend.app.db as db_module
    from backend.app.db import get_engine, init_engine, reset_engine
    from backend.app.models import Base

    reset_engine()
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())


def test_features_shape_and_order():
    from backend.ml.features import FEATURE_FIELDS, extract_features

    assert len(FEATURE_FIELDS) == 12
    v = {
        "heart_rate": 80,
        "spo2": 97,
        "temperature": 37,
        "hrv": 40,
        "respiration_rate": 16,
        "blood_pressure": {"systolic": 130, "diastolic": 85},
    }
    feats = extract_features(v)
    assert len(feats) == 12
    # Pulse pressure = 130-85 = 45
    assert feats[7] == pytest.approx(45.0)
    # MAP = 85 + 45/3 = 100
    assert feats[8] == pytest.approx(100.0)
    assert feats[9] == pytest.approx(3.0)  # spo2_deficit
    assert feats[10] == pytest.approx(0.0)  # temp_deviation
    assert feats[11] == 2  # hr_zone (60<=80<100)


def test_rule_based_model_normal():
    from backend.ml.model import VitalSignsModel

    m = VitalSignsModel(use_xgboost=False)
    p = m.predict({"heart_rate": 72, "spo2": 98, "temperature": 36.8, "hrv": 45, "respiration_rate": 16,
                  "blood_pressure": {"systolic": 120, "diastolic": 80}})
    assert p.risk_level == "normal"
    assert p.model_type == "rule_based"
    assert len(p.explanations) <= 3
    assert 0 <= p.confidence <= 1


def test_rule_based_model_critical_low_spo2():
    from backend.ml.model import VitalSignsModel

    m = VitalSignsModel(use_xgboost=False)
    p = m.predict({"heart_rate": 80, "spo2": 85, "temperature": 37, "hrv": 40, "respiration_rate": 16,
                  "blood_pressure": {"systolic": 120, "diastolic": 80}})
    assert p.risk_level == "critical"


def test_model_info():
    from backend.ml.model import VitalSignsModel

    m = VitalSignsModel(use_xgboost=False)
    info = m.info()
    assert info["classes"] == ["normal", "warning", "critical"]
    assert len(info["features"]) == 12


def test_shap_explanation_top3():
    from backend.ml.explain import explain

    feats = [120, 96, 38, 30, 25, 185, 95, 90, 120, 4, 1, 3]
    ex = explain(feats)
    assert len(ex) == 3
    assert all({"feature", "value", "contribution", "method"} <= set(e) for e in ex)


def test_drift_no_baseline():
    from backend.ml.drift import check_drift

    rep = check_drift([72, 98, 37, 40, 16, 120, 80], None)
    assert rep["drifted"] is False
    assert rep["reason"] == "no_baseline"


def test_drift_detects_outlier():
    from backend.ml.drift import check_drift

    baseline = {
        "mean": {"heart_rate": 72, "spo2": 98, "temperature": 37, "hrv": 40,
                "respiration_rate": 16, "systolic_bp": 120},
        "std": {"heart_rate": 5, "spo2": 1, "temperature": 0.3, "hrv": 5,
                "respiration_rate": 2, "systolic_bp": 10},
    }
    # Heart rate 200 -> z huge -> drifted.
    rep = check_drift([200, 98, 37, 40, 16, 120], baseline)
    assert rep["drifted"] is True


def test_registry_create_and_get_active():
    _setup_db()
    from backend.ml.features import FEATURE_FIELDS, RISK_CLASSES
    from backend.ml.registry import create_model_version, get_active_model

    mv = create_model_version(
        version="v-test-1",
        model_type="rule_based",
        metrics={"accuracy": 0.9},
        feature_schema=list(FEATURE_FIELDS),
        classes=list(RISK_CLASSES),
        activate=True,
    )
    assert mv.version == "v-test-1"
    active = get_active_model()
    assert active is not None and active.version == "v-test-1"


def test_train_script_synthetic():
    """Run the training script with synthetic data (registers a model)."""
    _setup_db()
    import train_model

    X, y = train_model.make_synthetic(200)
    summary = train_model.train(X, y, eval_split=False, artifact_path=None, notes="test")
    assert "version" in summary
    assert summary["model_type"] in {"xgboost", "rule_based"}