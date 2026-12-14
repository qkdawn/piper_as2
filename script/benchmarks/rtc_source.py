"""Read-only SDK sampler for CLI benchmarks, separate from the browser session."""

import json
import os
import queue
import subprocess
import threading
import time
from collections import defaultdict

from sensors.adapters import VIDEO_KEY
from sensors.quality import Metric, compact
from sensors.schema import root


class RTCSource:
    def __init__(self, ip):
        python = root / (
            ".venv-webrtc/Scripts/python.exe" if os.name == "nt" else ".venv-webrtc/bin/python"
        )
        self.child = subprocess.Popen(
            [str(python), "-X", "utf8", "-u", str(root / "script/as2-sensor-rtc.py"), ip],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.rx = queue.Queue(32)
        self.ready = False
        self.origin = ip
        self.local = ""
        self.selected = None
        self.metrics = defaultdict(Metric)
        self.overflow = 0
        self.closed = threading.Event()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.child.stdout:
            if self.closed.is_set():
                return
            try:
                data = json.loads(line)
                if isinstance(data, list) and len(data) == 2:
                    self.rx.put_nowait((data, len(line)))
            except (ValueError, queue.Full):
                self.overflow += 1
                continue

    def update(self, wanted):
        if self.selected != wanted:
            self.child.stdin.write((json.dumps(sorted(wanted)) + "\n").encode())
            self.child.stdin.flush()
            self.selected = wanted.copy()
        try:
            (t, m), size = self.rx.get(timeout=0.03)
        except queue.Empty:
            if self.child.poll() is not None:
                raise RuntimeError("WebRTC 已断开")
            return
        if t == "error":
            raise RuntimeError("WebRTC " + str(m)[:60])
        if t == "connected":
            self.ready = True
            self.origin = m["remote"]
            self.local = m.get("local", "")
        elif t in wanted:
            now = time.perf_counter()
            if t == VIDEO_KEY:
                size = m["bytes"]
            if "motor_state" in m:
                m["motor_state"] = m["motor_state"][:12]
            self.metrics[t].add(size, now)
            self.metrics[t].sample(t, compact(m))

    def close(self):
        self.closed.set()
        try:
            self.child.stdin.close()
            self.child.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self.child.terminate()
            self.child.wait(timeout=4)
        self.child.stdout.close()
