"""Alert engine tests: rules, cooldown, escalation, silence, channels."""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import backend.app.db as db_module  # noqa: E402
from backend.alerts.engine import AlertEngine, EngineConfig, rule_matches  # noqa: E402
from backend.alerts.silence import create_silence, is_silenced  # noqa: E402
from backend.app.db import get_engine, get_session, init_engine, reset_engine  # noqa: E402
from backend.app.models import (  # noqa: E402
    Alert,
    AlertRule,
    Base,
    Patient,
    utcnow,
)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("JWT_SECRET_KEY", "alert-test-secret-key-at-least-32-bytes-long")


@pytest.fixture()
def ctx():
    reset_engine()
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())
    s = get_session()
    db_module.bind_request_session(s)
    patient = Patient(patient_code="P-TEST", name="Test Patient", created_at=utcnow(), updated_at=utcnow())
    s.add(patient)
    s.commit()
    pid = patient.id
    yield pid
    db_module.pop_request_session()
    s.close()


@pytest.fixture()
def session(ctx):
    return get_session()


def _rule(metric="heart_rate", operator=">", threshold=150, severity="critical", cooldown=60,
          channels=("websocket",), name="High HR", escalate_after_minutes=None):
    session = get_session()
    r = AlertRule(
        name=name,
        metric=metric,
        operator=operator,
        threshold=threshold,
        severity=severity,
        cooldown_seconds=cooldown,
        channels=list(channels),
        escalate_after_minutes=escalate_after_minutes,
    )
    session.add(r)
    session.commit()
    return r


def _values(hr=160, spo2=98, temp=37, resp=16, sys_p=120, dia_p=80):
    return {
        "heart_rate": hr,
        "spo2": spo2,
        "temperature": temp,
        "hrv": 40,
        "respiration_rate": resp,
        "systolic_bp": sys_p,
        "diastolic_bp": dia_p,
        "blood_pressure": {"systolic": sys_p, "diastolic": dia_p},
    }


def test_rule_matches_operator():
    r = AlertRule(name="x", metric="heart_rate", operator=">", threshold=100, severity="warning")
    assert rule_matches(r, {"heart_rate": 120})
    assert not rule_matches(r, {"heart_rate": 90})


def test_engine_fires_critical_rule(ctx, session):
    _rule(severity="critical", threshold=150)
    engine = AlertEngine(EngineConfig())
    fired = engine.evaluate(ctx, _values())
    assert len(fired) == 1
    assert fired[0]["severity"] == "critical"
    assert session.query(Alert).count() == 1


def test_engine_cooldown_dedups(ctx, session):
    _rule(severity="critical", threshold=150, cooldown=600)
    engine = AlertEngine(EngineConfig())
    first = engine.evaluate(ctx, _values())
    second = engine.evaluate(ctx, _values())
    assert len(first) == 1
    assert len(second) == 0  # within cooldown


def test_engine_silence_suppresses(ctx, session):
    rule = _rule(severity="critical", threshold=150, cooldown=0)
    create_silence(
        patient_id=ctx,
        rule_id=rule.id,
        starts_at=utcnow() - timedelta(minutes=1),
        ends_at=utcnow() + timedelta(minutes=60),
        reason="test",
    )
    assert is_silenced(patient_id=ctx, rule_id=rule.id)
    engine = AlertEngine(EngineConfig())
    fired = engine.evaluate(ctx, _values())
    assert len(fired) == 0


def test_escalation_warning_to_critical(ctx, session):
    _rule(metric="heart_rate", operator=">", threshold=120, severity="warning", cooldown=0,
          escalate_after_minutes=0, name="Tachy")
    engine = AlertEngine(EngineConfig(escalation_after_minutes=0))
    fired = engine.evaluate(ctx, _values(hr=140))
    assert len(fired) == 1 and fired[0]["severity"] == "warning"
    alert = session.query(Alert).first()
    alert.fired_at = utcnow() - timedelta(minutes=10)
    session.commit()
    escalated = engine.sweep_escalations()
    assert len(escalated) == 1
    session.expire_all()
    alert = session.query(Alert).first()
    assert alert.severity == "critical"
    assert alert.escalated_from == "warning"


def test_channels_receive_fire(ctx, session):
    captured = []

    class Capture:
        name = "websocket"

        def dispatch(self, payload):
            captured.append(payload)

    _rule(severity="critical", threshold=150, cooldown=0)
    engine = AlertEngine(EngineConfig(), channels=[Capture()])
    engine.evaluate(ctx, _values())
    assert len(captured) == 1
    assert captured[0]["severity"] == "critical"


def test_no_fire_when_values_normal(ctx, session):
    _rule(severity="critical", threshold=150, cooldown=0)
    engine = AlertEngine(EngineConfig())
    fired = engine.evaluate(ctx, _values(hr=70))
    assert len(fired) == 0