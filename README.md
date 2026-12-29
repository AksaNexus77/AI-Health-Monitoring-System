# AI-HMS · AI Health Monitoring System

> Real-time patient vital signs monitoring with edge AI, IoT cloud integration, and a live web dashboard.

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    RASPBERRY PI (Edge Device)                   │
│                                                                 │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │   MAX30100   │  │    AD8232    │  │       DS18B20        │  │
│  │  HR + SpO₂  │  │  ECG Signal  │  │    Temperature       │  │
│  │  I²C 0x57   │  │  SPI/MCP3008 │  │      1-Wire          │  │
│  └──────┬───────┘  └──────┬───────┘  └──────────┬───────────┘  │
│         └────────────────┬┘                     │              │
│                   ┌──────▼──────────────────────▼──────────┐   │
│                   │         sensor_manager.py               │   │
│                   │    (reads, validates, normalises)       │   │
│                   └──────────────┬──────────────────────────┘   │
│                                  │                              │
│                   ┌──────────────▼──────────────────────────┐   │
│                   │          ml_model.py (XGBoost)          │   │
│                   │   Feature Eng → Risk Classification     │   │
│                   │   Normal / Warning / Critical            │   │
│                   └──────────────┬──────────────────────────┘   │
│                                  │                              │
│                   ┌──────────────▼──────────────────────────┐   │
│                   │           app.py (Flask + SocketIO)     │   │
│                   │   REST API + WebSocket + Alert Engine   │   │
│                   └────────┬──────────────┬─────────────────┘   │
│                            │              │                     │
│               ┌────────────▼─┐       ┌───▼──────────────────┐  │
│               │  SQLite DB   │       │   MQTT Cloud Sync    │  │
│               │  data_logger │       │   (AWS IoT / MQTT)   │  │
│               └──────────────┘       └──────────────────────┘  │
└──────────────────────────┬──────────────────────────────────────┘
                           │ Wi-Fi / LAN
          ┌────────────────▼──────────────────────┐
          │        Web Dashboard (Browser)         │
          │  HTML + CSS + JS + Chart.js            │
          │  Live vitals · ECG · Trends · Alerts   │
          └───────────────────────────────────────┘
```

---

## Tech Stack

| Layer           | Technology                          |
|-----------------|-------------------------------------|
| Hardware        | Raspberry Pi 4B                     |
| HR / SpO₂       | MAX30100 (I²C)                      |
| ECG             | AD8232 → MCP3008 ADC (SPI)          |
| Temperature     | DS18B20 (1-Wire)                    |
| Language        | Python 3.11+                        |
| Web Framework   | Flask + Flask-SocketIO              |
| AI / ML         | XGBoost classifier                  |
| Data Storage    | SQLite (local edge storage)         |
| Cloud           | MQTT / AWS IoT (configurable)       |
| Frontend        | HTML5 + CSS3 + Vanilla JS + Chart.js|
| Communication   | Wi-Fi (WebSocket + REST)            |

---

## Project Structure

```
AI-HMS/
├── backend/
│   ├── app.py              # Flask server, WebSocket, REST API
│   ├── sensor_manager.py   # MAX30100 / AD8232 / DS18B20 drivers
│   ├── ml_model.py         # XGBoost risk classification
│   ├── alert_manager.py    # Alert rules, email notifications
│   ├── data_logger.py      # SQLite persistence
│   ├── cloud_sync.py       # MQTT IoT cloud push
│   ├── train_model.py      # Standalone model training script
│   ├── setup_hardware.py   # Raspberry Pi hardware setup
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── index.html          # Dashboard SPA
│   ├── style.css           # Dark medical UI theme
│   └── app.js              # WebSocket client, charts, ECG
└── README.md
```

---

## Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/yourorg/ai-hms.git
cd ai-hms/backend

# Create virtual environment (optional but recommended)
python3 -m venv venv && source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
# Edit .env — set HARDWARE_MODE=simulation for development
```

### 3. (Raspberry Pi only) Set up hardware

```bash
sudo python3 setup_hardware.py --install-deps
# Reboot after first run for 1-Wire to activate
sudo reboot
```

### 4. Train / pre-load AI model

```bash
# Generate synthetic training data and train
python3 train_model.py --n-samples 10000 --eval

# Or train on your own labelled CSV
python3 train_model.py --data your_data.csv --eval
```

### 5. Run the server

```bash
# Development
python3 app.py

# Production (Gunicorn + eventlet)
gunicorn --worker-class eventlet -w 1 -b 0.0.0.0:5000 app:app
```

### 6. Open the dashboard

```
http://localhost:5000          # development machine
http://<pi-ip-address>:5000   # from any device on the same network
```

---

## REST API Reference

| Endpoint                          | Method | Description                     |
|-----------------------------------|--------|---------------------------------|
| `/api/health`                     | GET    | Server health check             |
| `/api/monitoring/start`           | POST   | Start monitoring loop           |
| `/api/monitoring/stop`            | POST   | Stop monitoring loop            |
| `/api/monitoring/status`          | GET    | Monitoring state                |
| `/api/vitals/latest`              | GET    | Latest vitals reading           |
| `/api/vitals/history?hours=1`     | GET    | Historical readings             |
| `/api/vitals/stats?hours=1`       | GET    | Aggregated statistics           |
| `/api/alerts`                     | GET    | Recent alerts                   |
| `/api/alerts/<id>/acknowledge`    | POST   | Acknowledge an alert            |
| `/api/patient`                    | GET    | Patient information             |
| `/api/patient`                    | PUT    | Update patient information      |
| `/api/sensors/status`             | GET    | Sensor connection status        |
| `/api/model/info`                 | GET    | AI model details                |
| `/api/export/csv?hours=24`        | GET    | Download CSV export             |

---

## WebSocket Events

| Event (server→client) | Payload                        |
|-----------------------|--------------------------------|
| `connected`           | `{ message, patient_id }`      |
| `vitals_update`       | Full vitals + AI analysis JSON |
| `alert`               | Alert object                   |
| `history_data`        | `{ records: [...] }`           |

| Event (client→server) | Payload                           |
|-----------------------|-----------------------------------|
| `request_history`     | `{ hours: 1, limit: 60 }`         |

---

## AI Model

### Features (12 total)

| Feature               | Source            |
|-----------------------|-------------------|
| heart_rate            | MAX30100          |
| spo2                  | MAX30100          |
| temperature           | DS18B20           |
| hrv (RMSSD)           | AD8232 derived    |
| respiration_rate      | HRV derived       |
| systolic_bp           | Windkessel model  |
| diastolic_bp          | Windkessel model  |
| pulse_pressure        | Engineered        |
| mean_arterial_pressure| Engineered        |
| spo2_deficit          | Engineered        |
| temp_deviation        | Engineered        |
| hr_zone               | Engineered        |

### Risk Classes

| Class    | Meaning                                              |
|----------|------------------------------------------------------|
| Normal   | All vitals within acceptable clinical ranges         |
| Warning  | One or more vitals outside normal, requires watching |
| Critical | Immediate medical intervention recommended           |

### Clinical Alert Thresholds

| Vital       | Warning Range    | Critical Range        |
|-------------|------------------|-----------------------|
| Heart Rate  | <60 or >100 bpm  | <40 or >150 bpm       |
| SpO₂        | <95%             | <88%                  |
| Temperature | >37.5°C          | >39.5°C or <35.0°C    |
| Systolic BP | >140 or <90 mmHg | >180 or <70 mmHg      |
| Respiration | >20 or <12 /min  | >30 or <8 /min        |

---

## Wiring Diagram (Raspberry Pi 4B)

```
Raspberry Pi GPIO Pinout
────────────────────────────────────────────────────
 Pin 1  (3.3V)  → MAX30100 VCC, MCP3008 VDD/VREF, DS18B20 VCC
 Pin 3  (GPIO2) → MAX30100 SDA
 Pin 5  (GPIO3) → MAX30100 SCL
 Pin 6  (GND)   → All GND
 Pin 7  (GPIO4) → DS18B20 DQ (+ 4.7kΩ pull-up to 3.3V)
 Pin 19 (MOSI)  → MCP3008 DIN
 Pin 21 (MISO)  → MCP3008 DOUT
 Pin 23 (SCLK)  → MCP3008 CLK
 Pin 24 (CE0)   → MCP3008 CS/SHDN
 MCP3008 CH0    → AD8232 OUTPUT
 Pin 11 (GPIO17)→ AD8232 SDN
```

---

## Environment Variables

| Variable              | Default         | Description                       |
|-----------------------|-----------------|-----------------------------------|
| `HARDWARE_MODE`       | `simulation`    | `hardware` or `simulation`        |
| `PATIENT_ID`          | `P-001`         | Patient identifier                |
| `SAMPLING_INTERVAL`   | `2.0`           | Seconds between readings          |
| `CLOUD_ENABLED`       | `false`         | Enable MQTT cloud push            |
| `MQTT_BROKER`         | -               | MQTT broker hostname              |
| `MQTT_PORT`           | `8883`          | MQTT broker port (TLS)            |
| `MQTT_TOPIC`          | `ai-hms/vitals` | MQTT topic to publish             |
| `ALERT_EMAIL_ENABLED` | `false`         | Enable email alerts for critical  |
| `SMTP_HOST`           | `smtp.gmail.com`| SMTP server                       |
| `SMTP_USER`           | -               | SMTP username                     |
| `SMTP_PASS`           | -               | SMTP app password                 |
| `ALERT_RECIPIENT`     | -               | Doctor email address              |

---

## Use Cases

- **Remote Patient Monitoring** — Doctors access live dashboard from anywhere
- **COVID-19 / Chronic Patients** — 24/7 continuous SpO₂ and temperature tracking
- **Ambulance Monitoring** — Real-time vitals sent to receiving hospital via cloud
- **Post-operative Care** — Automated alerts reduce nursing workload
- **Reducing Hospital Visits** — AI early warning catches deterioration before it escalates

---

## License

MIT License. See `LICENSE` for details.
