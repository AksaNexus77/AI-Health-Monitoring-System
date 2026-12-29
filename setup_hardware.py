#!/usr/bin/env python3
"""
Raspberry Pi Hardware Setup Script for AI-HMS
Configures GPIO, I2C, SPI, and 1-Wire interfaces.
Run once before starting the main server.
"""

import os
import sys
import subprocess
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("AI-HMS Setup")


def run_cmd(cmd, check=True):
    logger.info("Running: %s", cmd)
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0 and check:
        logger.error("Command failed: %s\nSTDERR: %s", cmd, result.stderr)
    return result


def check_root():
    if os.geteuid() != 0:
        logger.error("This script must be run as root (sudo python3 setup_hardware.py)")
        sys.exit(1)


def enable_i2c():
    logger.info("=== Enabling I2C ===")
    run_cmd("raspi-config nonint do_i2c 0")
    run_cmd("modprobe i2c-dev", check=False)
    run_cmd("modprobe i2c-bcm2708", check=False)
    logger.info("I2C enabled.")


def enable_spi():
    logger.info("=== Enabling SPI ===")
    run_cmd("raspi-config nonint do_spi 0")
    run_cmd("modprobe spi-bcm2835", check=False)
    logger.info("SPI enabled.")


def enable_onewire():
    logger.info("=== Enabling 1-Wire (DS18B20) ===")
    # Add to /boot/config.txt if not present
    config_path = "/boot/config.txt"
    with open(config_path, "r") as f:
        content = f.read()

    if "dtoverlay=w1-gpio" not in content:
        with open(config_path, "a") as f:
            f.write("\n# AI-HMS 1-Wire for DS18B20\ndtoverlay=w1-gpio\n")
        logger.info("Added w1-gpio overlay to /boot/config.txt (reboot required).")
    else:
        logger.info("1-Wire overlay already present.")

    run_cmd("modprobe w1-gpio", check=False)
    run_cmd("modprobe w1-therm", check=False)


def verify_sensors():
    logger.info("=== Verifying Sensors ===")

    # I2C scan
    logger.info("Scanning I2C bus 1…")
    result = run_cmd("i2cdetect -y 1", check=False)
    if result.returncode == 0:
        output = result.stdout
        if "57" in output:
            logger.info("✓ MAX30100 detected at 0x57")
        else:
            logger.warning("✗ MAX30100 NOT found at 0x57 — check wiring: VCC→3.3V, GND→GND, SDA→GPIO2, SCL→GPIO3")
    else:
        logger.warning("i2cdetect not available. Install with: apt-get install i2c-tools")

    # SPI check
    spi_devices = [f for f in os.listdir("/dev") if f.startswith("spidev")]
    if spi_devices:
        logger.info("✓ SPI devices: %s", spi_devices)
    else:
        logger.warning("✗ No SPI devices found. Ensure SPI is enabled and AD8232 is wired correctly.")

    # 1-Wire check
    w1_path = "/sys/bus/w1/devices/"
    if os.path.exists(w1_path):
        devices = [d for d in os.listdir(w1_path) if d.startswith("28-")]
        if devices:
            logger.info("✓ DS18B20 detected: %s", devices)
        else:
            logger.warning("✗ DS18B20 NOT found. Check: DQ→GPIO4, 4.7kΩ pull-up to 3.3V")
    else:
        logger.warning("✗ 1-Wire bus not initialized.")


def install_dependencies():
    logger.info("=== Installing Python Dependencies ===")
    run_cmd("pip3 install flask flask-socketio flask-cors xgboost numpy scikit-learn "
            "smbus2 RPi.GPIO spidev w1thermsensor paho-mqtt gunicorn eventlet --break-system-packages")
    run_cmd("apt-get install -y i2c-tools python3-pip python3-smbus", check=False)


def create_systemd_service():
    logger.info("=== Creating systemd service ===")
    service = """[Unit]
Description=AI Health Monitoring System
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/ai-hms/backend
ExecStart=/usr/bin/python3 app.py
Restart=always
RestartSec=5
Environment=HARDWARE_MODE=hardware
Environment=PATIENT_ID=P-001

[Install]
WantedBy=multi-user.target
"""
    with open("/etc/systemd/system/ai-hms.service", "w") as f:
        f.write(service)
    run_cmd("systemctl daemon-reload")
    run_cmd("systemctl enable ai-hms")
    logger.info("Service installed. Start with: systemctl start ai-hms")


def print_wiring_guide():
    print("""
╔══════════════════════════════════════════════════════════════╗
║                AI-HMS WIRING GUIDE (Raspberry Pi)           ║
╠══════════════════════════════════════════════════════════════╣
║ MAX30100 (Heart Rate + SpO₂) — I²C                          ║
║   VCC  → Pin 1  (3.3V)                                      ║
║   GND  → Pin 6  (GND)                                       ║
║   SDA  → Pin 3  (GPIO 2, I2C SDA)                           ║
║   SCL  → Pin 5  (GPIO 3, I2C SCL)                           ║
║   INT  → Pin 11 (GPIO 17, optional interrupt)               ║
╠══════════════════════════════════════════════════════════════╣
║ AD8232 (ECG) → MCP3008 ADC → SPI                            ║
║   AD8232 OUTPUT → MCP3008 CH0                               ║
║   MCP3008 VDD  → Pin 1  (3.3V)                              ║
║   MCP3008 VREF → Pin 1  (3.3V)                              ║
║   MCP3008 AGND → Pin 6  (GND)                               ║
║   MCP3008 DGND → Pin 6  (GND)                               ║
║   MCP3008 CLK  → Pin 23 (GPIO 11, SPI CLK)                  ║
║   MCP3008 DOUT → Pin 21 (GPIO 9,  SPI MISO)                 ║
║   MCP3008 DIN  → Pin 19 (GPIO 10, SPI MOSI)                 ║
║   MCP3008 CS   → Pin 24 (GPIO 8,  SPI CE0)                  ║
║   AD8232 SDN   → Pin 11 (GPIO 17)                           ║
║   AD8232 LO+   → Pin 13 (GPIO 27)                           ║
║   AD8232 LO-   → Pin 15 (GPIO 22)                           ║
╠══════════════════════════════════════════════════════════════╣
║ DS18B20 (Temperature) — 1-Wire                              ║
║   VCC → Pin 1  (3.3V)                                       ║
║   GND → Pin 6  (GND)                                        ║
║   DQ  → Pin 7  (GPIO 4, 1-Wire)  + 4.7kΩ pull-up to 3.3V   ║
╚══════════════════════════════════════════════════════════════╝
""")


if __name__ == "__main__":
    check_root()
    print_wiring_guide()
    enable_i2c()
    enable_spi()
    enable_onewire()

    if "--install-deps" in sys.argv:
        install_dependencies()

    verify_sensors()

    if "--service" in sys.argv:
        create_systemd_service()

    logger.info("""
Setup complete!
  Start the server:   python3 app.py
  Or as a service:    systemctl start ai-hms
  View dashboard:     http://<raspberry-pi-ip>:5000
""")
