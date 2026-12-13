"""Read the two project-local AS2 settings without exporting secrets to child processes."""
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import re

from dotenv import dotenv_values


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def local_device():
    # Re-read at connection time. Never populate browser fields with the key.
    try:
        values = dotenv_values(ENV_FILE, encoding="utf-8-sig", interpolate=False)
        ip = IPv4Address(values.get("UNITREE_ROBOT_IP") or "")
    except (OSError, ValueError):
        return "", ""
    if not any(ip in network for network in LAN):
        return "", ""
    key = (values.get("UNITREE_AES_KEY") or "").strip()
    return str(ip), key if re.fullmatch(r"[a-fA-F0-9]{32}", key) else ""


def key_for_ip(ip):
    configured, key = local_device()
    return key if configured == ip else ""
