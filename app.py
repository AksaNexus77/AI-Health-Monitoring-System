"""
AI Health Monitoring System (AI-HMS)
Main Flask Backend Server
Handles real-time vital signs, ML inference, alerting, and cloud sync
"""

import os
import time
import json
import threading
import logging
from datetime import datetime, timedelta
from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO, emit
from flask_cors import CORS

from sensor_manager import SensorManager
from ml_model import VitalSignsAIModel
from alert_manager import AlertManager
from alert_manager import DataLogger
from alert_manager import CloudSync


# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler("logs/ai_hms.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("AI-HMS")

# ── App Initialization ─────────────────────────────────────────────────────────
app = Flask(__name__, static_folder=".", static_url_path="")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "ai-hms-secret-2024")
CORS(app, resources={r"/api/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# ── Global Components ──────────────────────────────────────────────────────────
sensor_manager  = SensorManager()
ai_model        = VitalSignsAIModel()
alert_manager   = AlertManager(socketio)
data_logger     = DataLogger()
cloud_sync      = CloudSync()

monitoring_active   = False
monitoring_thread   = None
PATIENT_ID          = os.environ.get("PATIENT_ID", "P-001")
SAMPLING_INTERVAL   = float(os.environ.get("SAMPLING_INTERVAL", "2.0"))   # seconds


# ══════════════════════════════════════════════════════════════════════════════
#  MONITORING LOOP
# ══════════════════════════════════════════════════════════════════════════════

def monitoring_loop():
    """Continuously read sensors → run AI → broadcast → log → sync."""
    global monitoring_active
    logger.info("Monitoring loop started.")

    while monitoring_active:
        try:
            vitals = sensor_manager.read_all()
            if vitals is None:
                time.sleep(SAMPLING_INTERVAL)
                continue

            # AI inference
            risk_result = ai_model.predict(vitals)

            # Build payload
            payload = {
                "timestamp":    datetime.utcnow().isoformat() + "Z",
                "patient_id":   PATIENT_ID,
                "vitals":       vitals,
                "ai_analysis":  risk_result,
                "device_status": sensor_manager.get_status(),
            }

            # Check alerts
            alert_manager.evaluate(payload)

            # Broadcast to all WebSocket clients
            socketio.emit("vitals_update", payload)

            # Persist locally
            data_logger.log(payload)

            # Sync to cloud (non-blocking)
            threading.Thread(target=cloud_sync.push, args=(payload,), daemon=True).start()

        except Exception as exc:
            logger.error("Monitoring loop error: %s", exc, exc_info=True)

        time.sleep(SAMPLING_INTERVAL)

    logger.info("Monitoring loop stopped.")


# ══════════════════════════════════════════════════════════════════════════════
#  REST ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════════

# ── Frontend SPA ───────────────────────────────────────────────────────────────
@app.route("/")
def serve_frontend():
    return send_from_directory(app.static_folder, "index.html")


# ── Health ─────────────────────────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
def health_check():
    return jsonify({
        "status":     "online",
        "timestamp":  datetime.utcnow().isoformat() + "Z",
        "patient_id": PATIENT_ID,
        "monitoring": monitoring_active,
        "version":    "1.0.0",
    })


# ── Monitoring Control ─────────────────────────────────────────────────────────
@app.route("/api/monitoring/start", methods=["POST"])
def start_monitoring():
    global monitoring_active, monitoring_thread
    if monitoring_active:
        return jsonify({"success": False, "message": "Monitoring already running."}), 400

    monitoring_active = True
    monitoring_thread = threading.Thread(target=monitoring_loop, daemon=True)
    monitoring_thread.start()
    logger.info("Monitoring STARTED by API call.")
    return jsonify({"success": True, "message": "Monitoring started."})


@app.route("/api/monitoring/stop", methods=["POST"])
def stop_monitoring():
    global monitoring_active
    if not monitoring_active:
        return jsonify({"success": False, "message": "Monitoring not running."}), 400

    monitoring_active = False
    logger.info("Monitoring STOPPED by API call.")
    return jsonify({"success": True, "message": "Monitoring stopped."})


@app.route("/api/monitoring/status", methods=["GET"])
def monitoring_status():
    return jsonify({
        "active":     monitoring_active,
        "patient_id": PATIENT_ID,
        "interval":   SAMPLING_INTERVAL,
    })


# ── Vitals (latest + history) ──────────────────────────────────────────────────
@app.route("/api/vitals/latest", methods=["GET"])
def get_latest_vitals():
    record = data_logger.get_latest()
    if record is None:
        return jsonify({"message": "No data yet."}), 404
    return jsonify(record)


@app.route("/api/vitals/history", methods=["GET"])
def get_history():
    hours   = int(request.args.get("hours", 1))
    limit   = int(request.args.get("limit", 100))
    since   = datetime.utcnow() - timedelta(hours=hours)
    records = data_logger.get_since(since, limit)
    return jsonify({"count": len(records), "records": records})


@app.route("/api/vitals/stats", methods=["GET"])
def get_stats():
    hours = int(request.args.get("hours", 1))
    since = datetime.utcnow() - timedelta(hours=hours)
    stats = data_logger.compute_stats(since)
    return jsonify(stats)


# ── Alerts ─────────────────────────────────────────────────────────────────────
@app.route("/api/alerts", methods=["GET"])
def get_alerts():
    limit  = int(request.args.get("limit", 50))
    alerts = alert_manager.get_recent(limit)
    return jsonify({"count": len(alerts), "alerts": alerts})


@app.route("/api/alerts/<alert_id>/acknowledge", methods=["POST"])
def acknowledge_alert(alert_id):
    ok = alert_manager.acknowledge(alert_id)
    if ok:
        return jsonify({"success": True})
    return jsonify({"success": False, "message": "Alert not found."}), 404


# ── Patient Info ───────────────────────────────────────────────────────────────
@app.route("/api/patient", methods=["GET", "PUT"])
def patient_info():
    if request.method == "GET":
        return jsonify(data_logger.get_patient_info())
    data = request.json
    data_logger.update_patient_info(data)
    return jsonify({"success": True})


# ── Sensor Status ──────────────────────────────────────────────────────────────
@app.route("/api/sensors/status", methods=["GET"])
def sensor_status():
    return jsonify(sensor_manager.get_status())


# ── AI Model Info ──────────────────────────────────────────────────────────────
@app.route("/api/model/info", methods=["GET"])
def model_info():
    return jsonify(ai_model.get_info())


# ── Export ─────────────────────────────────────────────────────────────────────
@app.route("/api/export/csv", methods=["GET"])
def export_csv():
    hours = int(request.args.get("hours", 24))
    since = datetime.utcnow() - timedelta(hours=hours)
    csv_data = data_logger.export_csv(since)
    from flask import Response
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=vitals_{PATIENT_ID}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"}
    )


# ══════════════════════════════════════════════════════════════════════════════
#  WEBSOCKET EVENTS
# ══════════════════════════════════════════════════════════════════════════════

@socketio.on("connect")
def on_connect():
    logger.info("WebSocket client connected: %s", request.sid)
    emit("connected", {"message": "Connected to AI-HMS", "patient_id": PATIENT_ID})
    # Send latest immediately
    record = data_logger.get_latest()
    if record:
        emit("vitals_update", record)


@socketio.on("disconnect")
def on_disconnect():
    logger.info("WebSocket client disconnected: %s", request.sid)


@socketio.on("request_history")
def on_request_history(data):
    hours   = data.get("hours", 1)
    limit   = data.get("limit", 60)
    since   = datetime.utcnow() - timedelta(hours=hours)
    records = data_logger.get_since(since, limit)
    emit("history_data", {"records": records})


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    os.makedirs("logs", exist_ok=True)
    logger.info("Starting AI-HMS Backend on port 5000")
    # Auto-start monitoring
    monitoring_active = True
    monitoring_thread = threading.Thread(target=monitoring_loop, daemon=True)
    monitoring_thread.start()
    socketio.run(app, host="0.0.0.0", port=5000, debug=False)
