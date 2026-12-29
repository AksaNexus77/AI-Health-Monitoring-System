"""
Alert Manager  – evaluates vitals and fires alerts via WebSocket / email / SMS
Data Logger    – SQLite-backed persistence and statistics
Cloud Sync     – IoT cloud push (AWS IoT / MQTT stub, easily extended)
"""

import os
import csv
import json
import uuid
import smtplib
import logging
import sqlite3
import threading
import io
from datetime import datetime, timedelta
from collections import deque
from email.mime.text import MIMEText

logger = logging.getLogger("AI-HMS")


# ══════════════════════════════════════════════════════════════════════════════
#  ALERT MANAGER
# ══════════════════════════════════════════════════════════════════════════════

ALERT_RULES = [
    # (field_path, operator, value, severity, title, message_tpl)
    ("vitals.heart_rate",             "<",  50,    "critical", "Bradycardia",         "Heart rate critically low: {value:.0f} bpm"),
    ("vitals.heart_rate",             ">",  150,   "critical", "Severe Tachycardia",  "Heart rate critically high: {value:.0f} bpm"),
    ("vitals.heart_rate",             ">",  100,   "warning",  "Tachycardia",         "Elevated heart rate: {value:.0f} bpm"),
    ("vitals.spo2",                   "<",  88,    "critical", "Severe Hypoxemia",    "SpO2 dangerously low: {value:.1f}%"),
    ("vitals.spo2",                   "<",  95,    "warning",  "Hypoxemia",           "SpO2 below normal: {value:.1f}%"),
    ("vitals.temperature",            ">",  39.5,  "critical", "High Fever",          "Temperature critically elevated: {value:.1f}°C"),
    ("vitals.temperature",            ">",  37.5,  "warning",  "Fever",               "Elevated temperature: {value:.1f}°C"),
    ("vitals.temperature",            "<",  35.0,  "critical", "Hypothermia",         "Temperature critically low: {value:.1f}°C"),
    ("vitals.blood_pressure.systolic",">" ,  180,  "critical", "Hypertensive Crisis", "Systolic BP critically high: {value:.0f} mmHg"),
    ("vitals.blood_pressure.systolic",">" ,  140,  "warning",  "Hypertension",        "Elevated systolic BP: {value:.0f} mmHg"),
    ("vitals.blood_pressure.systolic","<" ,  90,   "critical", "Hypotension",         "Systolic BP critically low: {value:.0f} mmHg"),
    ("vitals.respiration_rate",       ">",  30,    "critical", "Severe Tachypnea",    "Respiration rate critically high: {value:.0f} /min"),
    ("vitals.respiration_rate",       "<",  8,     "critical", "Severe Bradypnea",    "Respiration rate critically low: {value:.0f} /min"),
]

COOLDOWN_SECONDS = 60   # don't re-fire same alert within this window


def _get_nested(data: dict, path: str):
    parts = path.split(".")
    val   = data
    for p in parts:
        if isinstance(val, dict):
            val = val.get(p)
        else:
            return None
    return val


class AlertManager:
    def __init__(self, socketio=None):
        self.socketio   = socketio
        self._alerts    = deque(maxlen=500)
        self._lock      = threading.Lock()
        self._cooldowns = {}   # rule_key → last_fired datetime
        self._email_cfg = {
            "enabled":   os.environ.get("ALERT_EMAIL_ENABLED", "false") == "true",
            "smtp_host": os.environ.get("SMTP_HOST", "smtp.gmail.com"),
            "smtp_port": int(os.environ.get("SMTP_PORT", "587")),
            "user":      os.environ.get("SMTP_USER", ""),
            "password":  os.environ.get("SMTP_PASS", ""),
            "recipient": os.environ.get("ALERT_RECIPIENT", ""),
        }
        logger.info("AlertManager initialized. Email alerts: %s", self._email_cfg["enabled"])

    def evaluate(self, payload: dict):
        fired = []
        for rule in ALERT_RULES:
            path, op, threshold, severity, title, msg_tpl = rule
            value = _get_nested(payload, path)
            if value is None:
                continue
            triggered = (
                (op == "<"  and value <  threshold) or
                (op == ">"  and value >  threshold) or
                (op == "<=" and value <= threshold) or
                (op == ">=" and value >= threshold)
            )
            if not triggered:
                continue

            rule_key = f"{path}_{op}_{threshold}"
            now      = datetime.utcnow()
            last     = self._cooldowns.get(rule_key)
            if last and (now - last).total_seconds() < COOLDOWN_SECONDS:
                continue

            self._cooldowns[rule_key] = now
            alert = {
                "id":           str(uuid.uuid4()),
                "timestamp":    now.isoformat() + "Z",
                "patient_id":   payload.get("patient_id"),
                "severity":     severity,
                "title":        title,
                "message":      msg_tpl.format(value=value),
                "value":        value,
                "threshold":    threshold,
                "acknowledged": False,
            }
            with self._lock:
                self._alerts.appendleft(alert)
            fired.append(alert)
            logger.warning("ALERT [%s] %s: %s", severity.upper(), title, alert["message"])

            if self.socketio:
                self.socketio.emit("alert", alert)

            if severity == "critical" and self._email_cfg["enabled"]:
                threading.Thread(target=self._send_email, args=(alert,), daemon=True).start()

        return fired

    def _send_email(self, alert: dict):
        cfg = self._email_cfg
        try:
            msg          = MIMEText(
                f"CRITICAL ALERT – Patient {alert['patient_id']}\n\n"
                f"{alert['message']}\n\n"
                f"Time: {alert['timestamp']}\n"
                f"Alert ID: {alert['id']}"
            )
            msg["Subject"] = f"⚠️ AI-HMS Critical Alert: {alert['title']}"
            msg["From"]    = cfg["user"]
            msg["To"]      = cfg["recipient"]

            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"]) as server:
                server.starttls()
                server.login(cfg["user"], cfg["password"])
                server.send_message(msg)
            logger.info("Alert email sent to %s", cfg["recipient"])
        except Exception as e:
            logger.error("Email send failed: %s", e)

    def get_recent(self, limit: int = 50) -> list:
        with self._lock:
            return list(self._alerts)[:limit]

    def acknowledge(self, alert_id: str) -> bool:
        with self._lock:
            for alert in self._alerts:
                if alert["id"] == alert_id:
                    alert["acknowledged"] = True
                    return True
        return False


# ══════════════════════════════════════════════════════════════════════════════
#  DATA LOGGER  (SQLite)
# ══════════════════════════════════════════════════════════════════════════════

DB_PATH = "data/vitals.db"

class DataLogger:
    def __init__(self):
        os.makedirs("data", exist_ok=True)
        self._conn  = sqlite3.connect(DB_PATH, check_same_thread=False)
        self._lock  = threading.Lock()
        self._latest = None
        self._init_db()
        logger.info("DataLogger initialized at %s", DB_PATH)

    def _init_db(self):
        with self._conn:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS vitals (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp    TEXT    NOT NULL,
                    patient_id   TEXT    NOT NULL,
                    heart_rate   REAL,
                    spo2         REAL,
                    temperature  REAL,
                    hrv          REAL,
                    sys_bp       REAL,
                    dia_bp       REAL,
                    respiration  REAL,
                    risk_level   TEXT,
                    risk_score   REAL,
                    payload_json TEXT
                )
            """)
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS patient_info (
                    key   TEXT PRIMARY KEY,
                    value TEXT
                )
            """)
            # Default patient info
            defaults = {
                "patient_id":   "P-001",
                "name":         "John Doe",
                "age":          "45",
                "gender":       "Male",
                "diagnosis":    "Hypertension, Type-2 Diabetes",
                "physician":    "Dr. Sarah Chen",
                "ward":         "Cardiology ICU – Room 4B",
                "admitted":     datetime.utcnow().strftime("%Y-%m-%d"),
            }
            for k, v in defaults.items():
                self._conn.execute(
                    "INSERT OR IGNORE INTO patient_info (key, value) VALUES (?, ?)", (k, v)
                )

    def log(self, payload: dict):
        vitals = payload.get("vitals", {})
        ai     = payload.get("ai_analysis", {})
        bp     = vitals.get("blood_pressure", {})

        with self._lock:
            self._conn.execute("""
                INSERT INTO vitals
                  (timestamp, patient_id, heart_rate, spo2, temperature, hrv,
                   sys_bp, dia_bp, respiration, risk_level, risk_score, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                payload["timestamp"],
                payload["patient_id"],
                vitals.get("heart_rate"),
                vitals.get("spo2"),
                vitals.get("temperature"),
                vitals.get("hrv"),
                bp.get("systolic"),
                bp.get("diastolic"),
                vitals.get("respiration_rate"),
                ai.get("risk_level"),
                ai.get("risk_score"),
                json.dumps(payload),
            ))
            self._conn.commit()
        self._latest = payload

    def get_latest(self):
        return self._latest

    def get_since(self, since: datetime, limit: int = 100) -> list:
        since_str = since.isoformat() + "Z"
        with self._lock:
            rows = self._conn.execute("""
                SELECT payload_json FROM vitals
                WHERE timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
            """, (since_str, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def compute_stats(self, since: datetime) -> dict:
        since_str = since.isoformat() + "Z"
        with self._lock:
            row = self._conn.execute("""
                SELECT
                  COUNT(*),
                  AVG(heart_rate), MIN(heart_rate), MAX(heart_rate),
                  AVG(spo2),       MIN(spo2),       MAX(spo2),
                  AVG(temperature),MIN(temperature),MAX(temperature),
                  AVG(sys_bp),     MIN(sys_bp),     MAX(sys_bp),
                  AVG(respiration),MIN(respiration),MAX(respiration),
                  AVG(hrv)
                FROM vitals WHERE timestamp >= ?
            """, (since_str,)).fetchone()

        if not row or row[0] == 0:
            return {"count": 0}

        labels = ["count",
                  "hr_avg","hr_min","hr_max",
                  "spo2_avg","spo2_min","spo2_max",
                  "temp_avg","temp_min","temp_max",
                  "sys_avg","sys_min","sys_max",
                  "resp_avg","resp_min","resp_max",
                  "hrv_avg"]
        stats = {k: (round(v, 2) if v is not None else None) for k, v in zip(labels, row)}
        return stats

    def export_csv(self, since: datetime) -> str:
        rows = self.get_since(since, limit=10000)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["timestamp","patient_id","heart_rate","spo2","temperature",
                         "hrv","sys_bp","dia_bp","respiration","risk_level","risk_score"])
        for r in rows:
            v = r.get("vitals", {})
            a = r.get("ai_analysis", {})
            bp= v.get("blood_pressure", {})
            writer.writerow([
                r["timestamp"], r["patient_id"],
                v.get("heart_rate"), v.get("spo2"), v.get("temperature"),
                v.get("hrv"), bp.get("systolic"), bp.get("diastolic"),
                v.get("respiration_rate"), a.get("risk_level"), a.get("risk_score")
            ])
        return output.getvalue()

    def get_patient_info(self) -> dict:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM patient_info").fetchall()
        return {k: v for k, v in rows}

    def update_patient_info(self, data: dict):
        with self._lock:
            for k, v in data.items():
                self._conn.execute(
                    "INSERT OR REPLACE INTO patient_info (key, value) VALUES (?, ?)", (k, str(v))
                )
            self._conn.commit()


# ══════════════════════════════════════════════════════════════════════════════
#  CLOUD SYNC  (IoT / MQTT)
# ══════════════════════════════════════════════════════════════════════════════

CLOUD_ENABLED = os.environ.get("CLOUD_ENABLED", "false") == "true"
MQTT_BROKER   = os.environ.get("MQTT_BROKER",  "mqtt.example.com")
MQTT_PORT     = int(os.environ.get("MQTT_PORT", "8883"))
MQTT_TOPIC    = os.environ.get("MQTT_TOPIC",   "ai-hms/vitals")
MQTT_CLIENT_ID= os.environ.get("MQTT_CLIENT_ID","ai-hms-edge-01")

class CloudSync:
    def __init__(self):
        self._client   = None
        self._connected = False
        self._queue     = deque(maxlen=200)   # local buffer when offline
        if CLOUD_ENABLED:
            self._connect()
        logger.info("CloudSync initialized. Cloud enabled: %s", CLOUD_ENABLED)

    def _connect(self):
        try:
            import paho.mqtt.client as mqtt
            self._client = mqtt.Client(MQTT_CLIENT_ID)
            self._client.on_connect    = self._on_connect
            self._client.on_disconnect = self._on_disconnect
            # TLS for production
            self._client.tls_set()
            self._client.connect_async(MQTT_BROKER, MQTT_PORT, keepalive=60)
            self._client.loop_start()
        except ImportError:
            logger.warning("paho-mqtt not installed. Cloud sync disabled.")
        except Exception as e:
            logger.error("MQTT connect failed: %s", e)

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            self._connected = True
            logger.info("MQTT connected to %s", MQTT_BROKER)
            # Drain buffered payloads
            while self._queue:
                self._publish(self._queue.popleft())
        else:
            logger.warning("MQTT connect failed with code %d", rc)

    def _on_disconnect(self, client, userdata, rc):
        self._connected = False
        logger.warning("MQTT disconnected (rc=%d). Will retry.", rc)

    def _publish(self, payload: dict):
        try:
            msg = json.dumps(payload)
            self._client.publish(MQTT_TOPIC, msg, qos=1)
        except Exception as e:
            logger.error("MQTT publish error: %s", e)
            self._queue.append(payload)

    def push(self, payload: dict):
        """Push vitals payload to cloud (called from background thread)."""
        if not CLOUD_ENABLED:
            return
        if self._connected:
            self._publish(payload)
        else:
            self._queue.append(payload)
            logger.debug("MQTT offline – payload buffered (%d queued)", len(self._queue))
