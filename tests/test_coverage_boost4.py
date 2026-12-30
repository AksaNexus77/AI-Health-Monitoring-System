"""Final coverage boost: max30102 mock, escalation helpers, silence list/edge."""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "backend"))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "cov4-secret-key-at-least-32-bytes-long")
os.environ.setdefault("RATELIMIT_DEFAULT", "100000/hour")


@pytest.fixture()
def db():
    from backend.app import db as db_module
    from backend.app.db import get_engine, init_engine, reset_engine
    from backend.app.models import Base, Patient

    reset_engine()
    init_engine(type(db_module.get_config().database)(url="sqlite:///:memory:"))
    Base.metadata.create_all(get_engine())
    s = db_module.get_session()
    for code in ("P-ESC1", "P-ESC2", "P-SIL"):
        if not s.query(Patient).filter_by(patient_code=code).first():
            s.add(Patient(patient_code=code, name=code,
                         created_at=__import__("datetime").datetime.utcnow(),
                         updated_at=__import__("datetime").datetime.utcnow()))
    s.commit()
    db_module.bind_request_session(s)
    yield s
    db_module.pop_request_session()
    reset_engine()


def _patient_id(code: str) -> str:
    from backend.app.db import get_session
    from backend.app.models import Patient

    s = get_session()
    p = s.query(Patient).filter_by(patient_code=code).first()
    return p.id if p else None


def test_max30102_mocked(monkeypatch):
    import sensors.max30102 as m30102

    class _FakeSmbus2:
        class SMBus:
            def __init__(self, bus): pass

            def write_byte_data(self, *a): pass

            def read_i2c_block_data(self, addr, reg, n):
                return [0x40, 0x01, 0x00]

    monkeypatch.setattr(m30102, "smbus2", _FakeSmbus2, raising=False)
    s = m30102.MAX30102Sensor()
    assert s.connect() is True
    r = s.read()
    assert "heart_rate" in r.values
    s.disconnect()


def test_escalation_helpers(db):
    from backend.alerts.escalation import escalation_minutes, maybe_escalate
    from backend.app.models import Alert, AlertRule, utcnow

    rule = AlertRule(name="esc", metric="heart_rate", operator=">", threshold=100,
                    severity="warning", cooldown_seconds=0, channels=["websocket"],
                    escalate_after_minutes=None)
    db.add(rule)
    db.commit()
    assert escalation_minutes(rule, 5) == 5  # falls back to default when None
    assert escalation_minutes(rule, 5) == 5

    old = utcnow() - timedelta(minutes=100)
    alert = Alert(patient_id=_patient_id("P-ESC1"), rule_id=rule.id, severity="warning",
                 title="t", message="m", metric="heart_rate", value=120,
                 threshold=100, fired_at=old)
    db.add(alert)
    db.commit()

    assert maybe_escalate(alert, rule, default_minutes=5) is True
    db.expire_all()
    assert db.get(Alert, alert.id).severity == "critical"
    assert db.get(Alert, alert.id).escalated_from == "warning"


def test_escalate_all(db):
    from backend.alerts.escalation import escalate_all
    from backend.app.models import Alert, AlertRule, utcnow

    rule = AlertRule(name="esc2", metric="heart_rate", operator=">", threshold=100,
                    severity="warning", cooldown_seconds=0, channels=["websocket"])
    db.add(rule)
    db.commit()
    db.add(Alert(patient_id=_patient_id("P-ESC2"), rule_id=rule.id, severity="warning", title="t",
               message="m", metric="heart_rate", value=130, threshold=100,
               fired_at=utcnow() - timedelta(minutes=100)))
    db.commit()
    result = escalate_all(default_minutes=5)
    assert isinstance(result, list)
    assert len(result) == 1


def test_silence_list_and_invalid(db):
    from backend.alerts.silence import create_silence, is_silenced, list_silences
    from backend.app.models import utcnow

    w = create_silence(patient_id=_patient_id("P-SIL"), rule_id=None,
                     starts_at=utcnow() - timedelta(minutes=1),
                     ends_at=utcnow() + timedelta(minutes=30),
                     reason="test", created_by=None)
    assert w.id is not None
    assert is_silenced(patient_id=_patient_id("P-SIL"), rule_id=None)
    lst = list_silences(patient_id=_patient_id("P-SIL"))
    assert any(x.id == w.id for x in lst)

    import pytest as _pytest

    with _pytest.raises(ValueError):
        create_silence(patient_id=None, rule_id=None,
                     starts_at=utcnow() + timedelta(minutes=1),
                     ends_at=utcnow(), reason="bad")