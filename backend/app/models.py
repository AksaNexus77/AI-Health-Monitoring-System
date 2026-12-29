"""SQLAlchemy models for AI-HMS.

Entities cover multi-patient ownership, monitoring sessions, vitals, alerts and
rules, audit logging, model registry, silence windows and cloud sync state.
All time columns are timezone-aware UTC where supported by the dialect.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .config import get_config


class UTCDateTime(TypeDecorator):
    """ISO-8601 UTC timestamp; returns naive UTC on read for portability."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)
        return value

    def process_result_value(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        return value


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Declarative base for all AI-HMS models."""


def utcnow() -> datetime:
    """Naive UTC timestamp (stored without tz for cross-dialect portability)."""
    from datetime import timezone

    return datetime.now(timezone.utc).replace(tzinfo=None)


# ══════════════════════════════════════════════════════════════════════════════
#  IDENTITY & ACCESS
# ══════════════════════════════════════════════════════════════════════════════


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # admin/doctor/nurse/viewer
    full_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)

    assignments: Mapped[list["PatientAssignment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("email", name="uq_users_email"),)


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Human-readable identifier used in API payloads, e.g. "P-001".
    patient_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    mrn: Mapped[Optional[str]] = mapped_column(String(100), unique=True, nullable=True)
    diagnosis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    physician: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    ward: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    admitted_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    sessions: Mapped[list["MonitoringSession"]] = relationship(back_populates="patient")
    readings: Mapped[list["VitalsReading"]] = relationship(back_populates="patient")


class PatientAssignment(Base):
    """Maps a user to the patients they may access (RBAC scope)."""

    __tablename__ = "patient_assignments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    can_write: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    user: Mapped[User] = relationship(back_populates="assignments")
    patient: Mapped[Patient] = relationship()

    __table_args__ = (UniqueConstraint("user_id", "patient_id", name="uq_assignment_user_patient"),)


# ══════════════════════════════════════════════════════════════════════════════
#  MONITORING
# ══════════════════════════════════════════════════════════════════════════════


class MonitoringSession(Base):
    """A per-patient monitoring session (start/stop, device, notes)."""

    __tablename__ = "monitoring_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")  # active/stopped
    sampling_interval_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="sessions")
    readings: Mapped[list["VitalsReading"]] = relationship(back_populates="session")

    __table_args__ = (UniqueConstraint("id", name="uq_session_id"),)


class VitalsReading(Base):
    """A single sensor-derived vitals sample for a patient."""

    __tablename__ = "vitals_readings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("monitoring_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Sensor source that produced the sample.
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="simulation")
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)

    # 12 canonical features (order is stable and matches ml/features.py).
    heart_rate: Mapped[float] = mapped_column(Float, nullable=False)
    spo2: Mapped[float] = mapped_column(Float, nullable=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False)
    hrv: Mapped[float] = mapped_column(Float, nullable=False)
    respiration_rate: Mapped[float] = mapped_column(Float, nullable=False)
    systolic_bp: Mapped[float] = mapped_column(Float, nullable=False)
    diastolic_bp: Mapped[float] = mapped_column(Float, nullable=False)
    pulse_pressure: Mapped[float] = mapped_column(Float, nullable=False)
    mean_arterial_pressure: Mapped[float] = mapped_column(Float, nullable=False)
    spo2_deficit: Mapped[float] = mapped_column(Float, nullable=False)
    temp_deviation: Mapped[float] = mapped_column(Float, nullable=False)
    hr_zone: Mapped[int] = mapped_column(Integer, nullable=False)

    # Raw extras not part of the 12-feature schema.
    ecg_samples: Mapped[Optional[list[float]]] = mapped_column(JSON, nullable=True)
    device_status: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # ML / alert outcome.
    risk_level: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    explanations: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    model_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # Sensor signal quality (0..1) per sensor.
    quality: Mapped[Optional[dict[str, float]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    patient: Mapped[Patient] = relationship(back_populates="readings")
    session: Mapped[Optional[MonitoringSession]] = relationship(back_populates="readings")

    __table_args__ = ()


# Composite index for history/stats queries (patient + time).
Index("ix_vitals_patient_timestamp", VitalsReading.patient_id, VitalsReading.timestamp)


# ══════════════════════════════════════════════════════════════════════════════
#  ALERTS
# ══════════════════════════════════════════════════════════════════════════════


class AlertRule(Base):
    """DB-driven alert rule (vital/operator/threshold/severity/cooldown/channels)."""

    __tablename__ = "alert_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Which patient / all patients.
    scope_patient_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Vital path, e.g. "heart_rate" or "blood_pressure.systolic".
    metric: Mapped[str] = mapped_column(String(100), nullable=False)
    operator: Mapped[str] = mapped_column(String(5), nullable=False)  # < <= > >=
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # warning/critical
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # List of channels: websocket/email/webhook/mqtt
    channels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Escalation: escalate severity to "critical" after N minutes if unacknowledged.
    escalate_after_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class Alert(Base):
    """An instance of a fired alert (deduplicated/cooldown handled in engine)."""

    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    patient_id: Mapped[str] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rule_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True, index=True
    )
    severity: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metric: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    fired_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    escalated_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    escalated_from: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    # Extra context (value history, links).
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)

    __table_args__ = ()


Index("ix_alerts_patient_fired", Alert.patient_id, Alert.fired_at)
Index("ix_alerts_patient_open", Alert.patient_id, Alert.acknowledged_at)


class SilenceWindow(Base):
    """Maintenance window during which alerts are silenced for a scope."""

    __tablename__ = "silence_windows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    patient_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("patients.id", ondelete="CASCADE"), nullable=True, index=True
    )
    rule_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_silence_range", "starts_at", "ends_at"),
    )


# ══════════════════════════════════════════════════════════════════════════════
#  AUDIT & MODEL REGISTRY & CLOUD
# ══════════════════════════════════════════════════════════════════════════════


class AuditLog(Base):
    """Append-only audit trail for every write and auth event."""

    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    actor_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    actor_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)  # patient.create etc.
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    patient_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, default="success")  # success/failure
    detail: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class ModelVersion(Base):
    """Versioned ML model registry with metadata, metrics and feature schema."""

    __tablename__ = "model_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    version: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    model_type: Mapped[str] = mapped_column(String(50), nullable=False, default="xgboost")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    train_date: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    trained_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    # Metrics dict (accuracy, f1, roc_auc, etc.)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Feature schema (list of names / order / types).
    feature_schema: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    classes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    artifact_uri: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Drift baseline (mean/std per feature) computed at train time.
    drift_baseline: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_model_active", "is_active"),)


class CloudSyncStatus(Base):
    """Snapshot of cloud sync health (one row, updated by the syncer)."""

    __tablename__ = "cloud_sync_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    queued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )