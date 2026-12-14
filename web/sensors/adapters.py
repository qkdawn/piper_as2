"""Additional input adapters. No ROS/DDS/Zenoh publications."""

import base64
import json
import os
import queue
import subprocess
import threading
import time
from collections import defaultdict

from worker_io import launch, send_line, stop_worker
from .body_record import BODY_TOPICS
from .schema import ROBOT, name, root, ros_name
from .collector import CdrSource
from .quality import Metric, compact
from .relay import local_topic, unpack, SENSORS

VIDEO_KEY = "webrtc/video"
RTC = {
    k: ROBOT[k]
    for k in ("rt/lf/sportmodestate", "rt/lf/lowstate", "rt/lf/bmsstate", "rt/lf/mainboardstate")
}
RTC[VIDEO_KEY] = None
BRIDGE = {k: v for k, v in ROBOT.items() if k in SENSORS}
RECORDABLE = BODY_TOPICS | {
    k
    for k, v in ROBOT.items()
    if ros_name(v).startswith(("geometry_msgs/", "nav_msgs/", "sensor_msgs/", "tf2_msgs/"))
}


class RTCSource:
    records_cdr = False

    def __init__(self, ip):
        python = root / (
            ".venv-webrtc/Scripts/python.exe" if os.name == "nt" else ".venv-webrtc/bin/python"
        )
        args = [str(python), "-X", "utf8", "-u", str(root / "script/as2-sensor-rtc.py"), ip]
        self.child = launch(args, stderr=subprocess.DEVNULL)
        self.rx = queue.Queue(32)
        self.ready = False
        self.origin = ip
        self.local = ""
        self.selected = None
        self.metrics = defaultdict(Metric)
        self.clouds = {}
        self.picture = None
        self.overflow = 0
        self.closed = threading.Event()
        threading.Thread(target=self._pump, daemon=True).start()

    def topics(self, relay):
        for t in RTC:
            kind = "H264 / JPEG" if t == VIDEO_KEY else "WebRTC JSON"
            yield t, [], dict(key=t, type=kind, present=True, visible=None, supported=True,
                              origin=[self.origin], error="")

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
            send_line(self.child, json.dumps(sorted(wanted)))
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
                self.picture = (now, base64.b64decode(m.pop("jpeg")))
                size = len(self.picture[1])
            if "motor_state" in m:
                m["motor_state"] = m["motor_state"][:12]
            self.metrics[t].add(size, now)
            self.metrics[t].sample(t, compact(m))

    def close(self):
        self.closed.set()
        stop_worker(self.child)


class BridgeSource(CdrSource):
    """Read exact keys only. The official plugin runs outside the web process."""

    decode_message = "CDR 解码失败"

    def __init__(self, endpoint, namespace="as2", kind="dds"):
        import zenoh
        import re

        if kind not in ("dds", "ros2dds") or not re.fullmatch(
            r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", namespace
        ):
            raise ValueError("无效的 Zenoh 命名空间或映射")
        self.namespace = namespace
        self.kind = kind
        config = zenoh.Config.from_json5(
            json.dumps(
                dict(
                    mode="client",
                    connect={"endpoints": [endpoint], "timeout_ms": 1000, "exit_on_failure": False},
                    open={"return_conditions": {"connect_scouted": False, "declares": False}},
                    scouting={"multicast": {"enabled": False}, "gossip": {"enabled": False}},
                )
            )
        )
        self.session = zenoh.open(config)
        self.rx = queue.Queue(2048)
        self.pending = 0
        self.queue_lock = threading.Lock()
        self.overflow = 0
        super().__init__()
        self.subs = {}
        self.ready = True
        self.origin = endpoint
        self.picture = None
        self.last_check = 0
        self.reconnects = 0
        self.had_connection = False

    def topics(self, relay):
        for t, message in BRIDGE.items():
            endpoints = relay.get("publishers", {}).get(t, [])
            yield t, endpoints, dict(
                key=self.key(t), type=name(message), present=True, supported=True,
                visible=bool(endpoints) if relay else None, origin=[self.origin], error="",
            )

    def key(self, t):
        return self.namespace + "/" + (local_topic(t) if self.kind == "dds" else t[3:])

    def enqueue(self, t, sample):
        arrival = time.time_ns()
        now = time.perf_counter()
        raw = bytes(sample.payload)
        try:
            with self.queue_lock:
                if self.pending + len(raw) > 64 * 1024**2:
                    raise queue.Full
                self.rx.put_nowait((t, raw, now, arrival))
                self.pending += len(raw)
        except queue.Full:
            self.overflow += 1

    def update(self, wanted):
        now = time.perf_counter()
        if now - self.last_check > 0.5:
            self.last_check = now
            linked = bool(list(self.session.info.routers_zid()) or list(self.session.info.peers_zid()))
            if linked and not self.ready and self.had_connection:
                self.reconnects += 1
            self.had_connection |= linked
            self.ready = linked
        wanted = wanted.intersection(BRIDGE)
        for t in self.subs.keys() - wanted:
            self.subs.pop(t).undeclare()
        for t in wanted - self.subs.keys():
            self.subs[t] = self.session.declare_subscriber(self.key(t), lambda s, k=t: self.enqueue(k, s))
        try:
            t, raw, now, arrival = self.rx.get(timeout=0.04)
            with self.queue_lock:
                self.pending -= len(raw)
        except queue.Empty:
            return
        if t not in wanted:
            return
        try:
            if self.kind == "dds":
                raw = unpack(t, raw)
            self.consume(t, raw, now, arrival)
        except Exception as exc:
            self.decode_error(t, exc)

    def close(self):
        self.session.close()
