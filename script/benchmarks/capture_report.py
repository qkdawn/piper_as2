"""Network invariants and atomic snapshots shared by the capture benchmarks."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

import psutil

from sensors.transport import interface_for


class BenchmarkLink:
    def __init__(self, ip, require_down):
        self.ip = ip
        self.nic = interface_for(ip)
        self.require_down = require_down
        self.check()

    def check(self):
        if interface_for(self.ip) != self.nic:
            raise RuntimeError("Network changed")
        if self.require_down:
            link = psutil.net_if_stats().get(self.require_down)
            if link and link.isup:
                raise RuntimeError("Cable connected: " + self.require_down)
            return False
        return None


def save_report(path, data, *, default=None):
    """Keep the last complete snapshot readable while sampling continues."""
    body = json.dumps(data, ensure_ascii=False, allow_nan=False, default=default)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_text(body, encoding="utf8")
        for attempt in range(6):
            try:
                staged.replace(path)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.01)
    finally:
        staged.unlink(missing_ok=True)
