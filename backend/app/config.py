"""Environment-driven configuration for AI-HMS.

All settings come from environment variables with safe defaults so the app can
run in simulation mode with zero hardware. Secrets are never committed; see
``.env.example`` for the full list and documentation.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]


def _bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _int(value: Optional[str], default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _float(value: Optional[str], default: float) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _url(value: Optional[str], default: str) -> str:
    return value.strip() if value and value.strip() else default


@dataclass(frozen=True)
class DatabaseConfig:
    """SQLAlchemy database configuration.

    ``DATABASE_URL`` selects the backend. When it starts with ``sqlite`` the app
    uses SQLite (local/dev/Pi). Otherwise it uses Postgres.
    """

    url: str
    echo: bool = False
    pool_size: int = 5
    max_overflow: int = 10
    sqlite_fallback: bool = True

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        url = _url(
            os.environ.get("DATABASE_URL"),
            "sqlite:///./data/ai_hms.db",
        )
        return cls(
            url=url,
            echo=_bool(os.environ.get("SQLALCHEMY_ECHO"), False),
            pool_size=_int(os.environ.get("SQLALCHEMY_POOL_SIZE"), 5),
            max_overflow=_int(os.environ.get("SQLALCHEMY_MAX_OVERFLOW"), 10),
            sqlite_fallback=_bool(os.environ.get("SQLITE_FALLBACK"), True),
        )

    @property
    def is_sqlite(self) -> bool:
        return self.url.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.url.startswith("postgresql")

    def display_url(self) -> str:
        """Redact password for logs."""
        if self.is_sqlite:
            return self.url
        try:
            from sqlalchemy.engine import make_url

            url = make_url(self.url)
            return url.set(password="***").render_as_string(hide_password=False)
        except Exception:  # pragma: no cover - defensive
            return "postgresql://***"


@dataclass(frozen=True)
class RedisConfig:
    """Redis cache + pub/sub configuration."""

    url: str
    ttl_seconds: int = 300
    key_prefix: str = "ai-hms"

    @classmethod
    def from_env(cls) -> "RedisConfig":
        return cls(
            url=_url(os.environ.get("REDIS_URL"), "redis://localhost:6379/0"),
            ttl_seconds=_int(os.environ.get("REDIS_TTL_SECONDS"), 300),
            key_prefix=os.environ.get("REDIS_KEY_PREFIX", "ai-hms"),
        )


@dataclass(frozen=True)
class AuthConfig:
    """JWT / authentication configuration."""

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    password_hash_rounds: int = 12

    @classmethod
    def from_env(cls) -> "AuthConfig":
        secret = os.environ.get("JWT_SECRET_KEY", "")
        if not secret:
            # Development-only fallback; production must set JWT_SECRET_KEY.
            secret = "dev-only-insecure-secret-change-me"
        return cls(
            jwt_secret=secret,
            jwt_algorithm=os.environ.get("JWT_ALGORITHM", "HS256"),
            access_token_minutes=_int(os.environ.get("JWT_ACCESS_TOKEN_MINUTES"), 30),
            refresh_token_days=_int(os.environ.get("JWT_REFRESH_TOKEN_DAYS"), 7),
            password_hash_rounds=_int(os.environ.get("PBKDF2_ROUNDS"), 12),
        )


@dataclass(frozen=True)
class SensorConfig:
    """Sensor / monitoring defaults."""

    hardware_mode: str = "simulation"
    sampling_interval_seconds: float = 2.0
    enable_signal_filtering: bool = True
    moving_avg_window: int = 5
    outlier_std_mult: float = 4.0

    @classmethod
    def from_env(cls) -> "SensorConfig":
        return cls(
            hardware_mode=os.environ.get("HARDWARE_MODE", "simulation").lower(),
            sampling_interval_seconds=_float(
                os.environ.get("SAMPLING_INTERVAL"), 2.0
            ),
            enable_signal_filtering=_bool(
                os.environ.get("ENABLE_SIGNAL_FILTERING"), True
            ),
            moving_avg_window=_int(os.environ.get("MOVING_AVG_WINDOW"), 5),
            outlier_std_mult=_float(os.environ.get("OUTLIER_STD_MULT"), 4.0),
        )


@dataclass(frozen=True)
class AlertConfig:
    """Alert defaults (DB rules override these per rule)."""

    default_cooldown_seconds: int = 60
    escalation_after_minutes: int = 5
    escalation_steps: int = 1
    ack_required_after_minutes: int = 60

    @classmethod
    def from_env(cls) -> "AlertConfig":
        return cls(
            default_cooldown_seconds=_int(
                os.environ.get("ALERT_DEFAULT_COOLDOWN_SECONDS"), 60
            ),
            escalation_after_minutes=_int(
                os.environ.get("ALERT_ESCALATION_MINUTES"), 5
            ),
            escalation_steps=_int(os.environ.get("ALERT_ESCALATION_STEPS"), 1),
            ack_required_after_minutes=_int(
                os.environ.get("ALERT_ACK_REQUIRED_MINUTES"), 60
            ),
        )


@dataclass(frozen=True)
class CloudConfig:
    """MQTT / cloud sync configuration."""

    enabled: bool = False
    mqtt_broker: str = "localhost"
    mqtt_port: int = 1883
    mqtt_topic_prefix: str = "ai-hms/vitals"
    mqtt_qos: int = 1
    mqtt_tls: bool = False
    mqtt_username: Optional[str] = None
    mqtt_password: Optional[str] = None
    webhook_url: Optional[str] = None
    aws_iot_endpoint: Optional[str] = None

    @classmethod
    def from_env(cls) -> "CloudConfig":
        return cls(
            enabled=_bool(os.environ.get("CLOUD_ENABLED"), False),
            mqtt_broker=os.environ.get("MQTT_BROKER", "localhost"),
            mqtt_port=_int(os.environ.get("MQTT_PORT"), 1883),
            mqtt_topic_prefix=os.environ.get("MQTT_TOPIC_PREFIX", "ai-hms/vitals"),
            mqtt_qos=_int(os.environ.get("MQTT_QOS"), 1),
            mqtt_tls=_bool(os.environ.get("MQTT_TLS"), False),
            mqtt_username=os.environ.get("MQTT_USERNAME") or None,
            mqtt_password=os.environ.get("MQTT_PASSWORD") or None,
            webhook_url=os.environ.get("WEBHOOK_URL") or None,
            aws_iot_endpoint=os.environ.get("AWS_IOT_ENDPOINT") or None,
        )


@dataclass(frozen=True)
class Config:
    """Aggregated application configuration."""

    database: DatabaseConfig = field(default_factory=DatabaseConfig.from_env)
    redis: RedisConfig = field(default_factory=RedisConfig.from_env)
    auth: AuthConfig = field(default_factory=AuthConfig.from_env)
    sensors: SensorConfig = field(default_factory=SensorConfig.from_env)
    alerts: AlertConfig = field(default_factory=AlertConfig.from_env)
    cloud: CloudConfig = field(default_factory=CloudConfig.from_env)
    environment: str = field(
        default_factory=lambda: os.environ.get("APP_ENV", "development")
    )
    log_level: str = field(default_factory=lambda: os.environ.get("LOG_LEVEL", "INFO"))

    @classmethod
    def from_env(cls) -> "Config":
        return cls()


def get_config() -> Config:
    """Return a fresh config (call at app-factory time)."""
    return Config.from_env()