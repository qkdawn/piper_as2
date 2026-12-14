"""Shared loopback defaults. CLI flags override environment values."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend/dist"
SENSOR_CACHE = ROOT / ".cache/sensors"
DASHBOARD_PORT = int(os.getenv("AS2_DASHBOARD_PORT", "8765"))
SENSOR_PORT = int(os.getenv("AS2_SENSOR_PORT", "8780"))
CONTROL_PORT = 8766
CAMERA_PORT = 8767
DIAGNOSTIC_PORT = 8770
NAVIGATION_PORT = CONTROL_PORT
CLOUD_PORT = DASHBOARD_PORT
ROS_DISTRO = os.getenv("AS2_ROS_DISTRO", "AS2-ROS2")
DDS_PYTHON = ROOT / ".venv-dds310/Scripts/python.exe"
MAPS = Path(os.getenv("AS2_MAPS", ROOT / "sensor-maps")).resolve()
