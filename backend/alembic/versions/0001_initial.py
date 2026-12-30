"""initial schema for AI-HMS (v2)

Creates all core tables: users, patients, patient_assignments,
monitoring_sessions, vitals_readings, alert_rules, alerts, silence_windows,
audit_log, model_versions, cloud_sync_status.

This migration is dialect-agnostic and runs on SQLite and Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("username", sa.String(100), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("full_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("is_superuser", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("last_login_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "patients",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_code", sa.String(50), nullable=False, unique=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("age", sa.Integer, nullable=True),
        sa.Column("gender", sa.String(20), nullable=True),
        sa.Column("mrn", sa.String(100), nullable=True, unique=True),
        sa.Column("diagnosis", sa.Text, nullable=True),
        sa.Column("physician", sa.String(150), nullable=True),
        sa.Column("ward", sa.String(100), nullable=True),
        sa.Column("admitted_at", sa.DateTime, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.create_table(
        "patient_assignments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("can_write", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("user_id", "patient_id", name="uq_assignment_user_patient"),
    )
    op.create_index("ix_patient_assignments_user_id", "patient_assignments", ["user_id"])
    op.create_index("ix_patient_assignments_patient_id", "patient_assignments", ["patient_id"])

    op.create_table(
        "monitoring_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_by", sa.String(36), nullable=True),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("ended_at", sa.DateTime, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("sampling_interval_seconds", sa.Float, nullable=False, server_default="2.0"),
        sa.Column("notes", sa.Text, nullable=True),
    )
    op.create_index("ix_monitoring_sessions_patient_id", "monitoring_sessions", ["patient_id"])

    op.create_table(
        "vitals_readings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("monitoring_sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source", sa.String(50), nullable=False, server_default="simulation"),
        sa.Column("timestamp", sa.DateTime, nullable=False),
        sa.Column("heart_rate", sa.Float, nullable=False),
        sa.Column("spo2", sa.Float, nullable=False),
        sa.Column("temperature", sa.Float, nullable=False),
        sa.Column("hrv", sa.Float, nullable=False),
        sa.Column("respiration_rate", sa.Float, nullable=False),
        sa.Column("systolic_bp", sa.Float, nullable=False),
        sa.Column("diastolic_bp", sa.Float, nullable=False),
        sa.Column("pulse_pressure", sa.Float, nullable=False),
        sa.Column("mean_arterial_pressure", sa.Float, nullable=False),
        sa.Column("spo2_deficit", sa.Float, nullable=False),
        sa.Column("temp_deviation", sa.Float, nullable=False),
        sa.Column("hr_zone", sa.Integer, nullable=False),
        sa.Column("ecg_samples", sa.JSON, nullable=True),
        sa.Column("device_status", sa.JSON, nullable=True),
        sa.Column("risk_level", sa.String(20), nullable=False, server_default="normal"),
        sa.Column("risk_score", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("explanations", sa.JSON, nullable=True),
        sa.Column("model_version", sa.String(50), nullable=True),
        sa.Column("quality", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_vitals_readings_patient_id", "vitals_readings", ["patient_id"])
    op.create_index("ix_vitals_readings_session_id", "vitals_readings", ["session_id"])
    op.create_index("ix_vitals_readings_timestamp", "vitals_readings", ["timestamp"])
    op.create_index("ix_vitals_patient_timestamp", "vitals_readings", ["patient_id", "timestamp"])

    op.create_table(
        "alert_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("scope_patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=True),
        sa.Column("metric", sa.String(100), nullable=False),
        sa.Column("operator", sa.String(5), nullable=False),
        sa.Column("threshold", sa.Float, nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("cooldown_seconds", sa.Integer, nullable=False, server_default="60"),
        sa.Column("is_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("channels", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("escalate_after_minutes", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_alert_rules_severity", "alert_rules", ["severity"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("metric", sa.String(100), nullable=False),
        sa.Column("value", sa.Float, nullable=True),
        sa.Column("threshold", sa.Float, nullable=True),
        sa.Column("fired_at", sa.DateTime, nullable=False),
        sa.Column("acknowledged_at", sa.DateTime, nullable=True),
        sa.Column("acknowledged_by", sa.String(36), nullable=True),
        sa.Column("escalated_at", sa.DateTime, nullable=True),
        sa.Column("escalated_from", sa.String(20), nullable=True),
        sa.Column("resolved_at", sa.DateTime, nullable=True),
        sa.Column("metadata", sa.JSON, nullable=False, server_default="{}"),
    )
    op.create_index("ix_alerts_patient_id", "alerts", ["patient_id"])
    op.create_index("ix_alerts_rule_id", "alerts", ["rule_id"])
    op.create_index("ix_alerts_severity", "alerts", ["severity"])
    op.create_index("ix_alerts_fired_at", "alerts", ["fired_at"])
    op.create_index("ix_alerts_patient_fired", "alerts", ["patient_id", "fired_at"])
    op.create_index("ix_alerts_patient_open", "alerts", ["patient_id", "acknowledged_at"])

    op.create_table(
        "silence_windows",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=True),
        sa.Column("rule_id", sa.String(36), nullable=True),
        sa.Column("starts_at", sa.DateTime, nullable=False),
        sa.Column("ends_at", sa.DateTime, nullable=False),
        sa.Column("reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_silence_windows_patient_id", "silence_windows", ["patient_id"])
    op.create_index("ix_silence_windows_rule_id", "silence_windows", ["rule_id"])
    op.create_index("ix_silence_range", "silence_windows", ["starts_at", "ends_at"])

    op.create_table(
        "audit_log",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=True),
        sa.Column("actor_email", sa.String(255), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(50), nullable=False),
        sa.Column("resource_id", sa.String(100), nullable=True),
        sa.Column("patient_id", sa.String(36), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False, server_default="success"),
        sa.Column("detail", sa.JSON, nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
    )
    op.create_index("ix_audit_log_at", "audit_log", ["at"])
    op.create_index("ix_audit_log_actor_id", "audit_log", ["actor_id"])
    op.create_index("ix_audit_log_action", "audit_log", ["action"])
    op.create_index("ix_audit_log_resource_id", "audit_log", ["resource_id"])
    op.create_index("ix_audit_log_patient_id", "audit_log", ["patient_id"])

    op.create_table(
        "model_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version", sa.String(50), nullable=False, unique=True),
        sa.Column("model_type", sa.String(50), nullable=False, server_default="xgboost"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("train_date", sa.DateTime, nullable=False),
        sa.Column("trained_at", sa.DateTime, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("feature_schema", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("classes", sa.JSON, nullable=False, server_default="[]"),
        sa.Column("artifact_uri", sa.String(500), nullable=True),
        sa.Column("drift_baseline", sa.JSON, nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_model_versions_version", "model_versions", ["version"], unique=True)
    op.create_index("ix_model_active", "model_versions", ["is_active"])

    op.create_table(
        "cloud_sync_status",
        sa.Column("id", sa.Integer, primary_key=True, server_default="1"),
        sa.Column("connected", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("queued", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("last_sync_at", sa.DateTime, nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cloud_sync_status")
    op.drop_table("model_versions")
    op.drop_table("audit_log")
    op.drop_table("silence_windows")
    op.drop_table("alerts")
    op.drop_table("alert_rules")
    op.drop_table("vitals_readings")
    op.drop_table("monitoring_sessions")
    op.drop_table("patient_assignments")
    op.drop_table("patients")
    op.drop_table("users")