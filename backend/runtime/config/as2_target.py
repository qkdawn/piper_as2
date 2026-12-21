"""Select a paired local AS2 without sending its credentials to the browser."""
from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
import re

from runtime.config.as2_config import LAN, local_device


def key_id(key):
    return sha256(bytes.fromhex(key)).hexdigest() if key else ""


def directory(name):
    root = Path.home()/".config/as2"
    if name == "default":
        return root
    if not re.fullmatch("[a-z0-9][a-z0-9_-]*", name):
        raise ValueError("Invalid AS2 profile")
    return root/"devices"/name


@dataclass(frozen=True)
class Target:
    name: str
    ip: str
    key: str = field(repr=False)

    @property
    def folder(self):
        return directory(self.name)

    @property
    def identity(self):
        return sha256(f"{self.name}/{self.ip}/{key_id(self.key)}".encode()).hexdigest()

    @property
    def alias(self):
        return "192.168.123.18" if self.name == "default" else "as2-" + self.name

    @property
    def port(self):
        # A port is only a lookup hint. Check the complete identity on reuse.
        if self.name == "default" and self.ip == local_device()[0]:
            return 8771
        return 10000 + int(self.identity[:8], 16) % 39000


def configured(name="default", ip=None):
    address, key = local_device() if name == "default" else local_device(directory(name)/"device.env")
    address = IPv4Address(ip or address)
    if not key or not any(address in network for network in LAN):
        raise ValueError("AS2 无线地址或设备密钥未配置")
    return Target(name, str(address), key)


def current(peer):
    if peer is None:
        return configured()
    if not peer.is_connected or peer.link_mode == "STA-T" or not getattr(peer, "ssh_key_id", ""):
        raise ValueError("当前连接无法确认本地 SSH 目标")
    profiles = directory("default")/"devices"
    names = ["default"] + [p.name for p in profiles.glob("*") if p.is_dir() and p.name != "default"]
    matches = []
    for name in names:
        try:
            target = configured(name, peer.ip)
        except ValueError:
            continue
        if key_id(target.key) == peer.ssh_key_id:
            matches.append(target)
    if len(matches) != 1:
        raise ValueError("当前 AS2 未配对或设备密钥重复，未连接 SSH")
    target = matches[0]
    if not (target.folder/"ssh.key").is_file():
        raise ValueError("当前 AS2 未配对 SSH")
    return target
