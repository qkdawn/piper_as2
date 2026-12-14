"""Additional input adapters. No ROS/DDS publications."""

import json
import queue
import threading
import time
from collections import defaultdict

from .body_record import BODY_TOPICS
from .schema import ROBOT, name, ros_name
from .collector import CdrSource
from .relay import local_topic, unpack, SENSORS
from .quality import Metric, compact

VIDEO_KEY = "webrtc/video"
RTC = {VIDEO_KEY, "rt/lf/sportmodestate", "rt/lf/lowstate", "rt/lf/bmsstate", "rt/lf/mainboardstate"}
BRIDGE = {k: v for k, v in ROBOT.items() if k in SENSORS}
RECORDABLE = BODY_TOPICS | {
    k
    for k, v in ROBOT.items()
    if ros_name(v).startswith(("geometry_msgs/", "nav_msgs/", "sensor_msgs/", "tf2_msgs/"))
}


class BrowserPreview:
    """Only receive telemetry and video metadata. Media stays in the browser."""
    records_cdr = False

    def __init__(self, origin, owner=None):
        self.origin, self.local, self.owner = origin, "", owner
        self.metrics = defaultdict(Metric)
        self.clouds = {}
        self.rx = queue.Queue(4)
        self.ready = False
        self.overflow = 0
        self.deadline = time.perf_counter() + 4 if owner else None

    def topics(self):
        for t in RTC:
            kind = "WebRTC Video" if t == VIDEO_KEY else "WebRTC JSON"
            yield t, [], dict(key=t, type=kind, present=True, visible=None, supported=True,
                              origin=[self.origin], error="")

    def receive(self, owner, frames):
        if not isinstance(owner, str) or not owner or self.owner not in (None, owner):
            raise ValueError("采集会话已变更")
        if not isinstance(frames, list) or len(frames) > 128:
            raise ValueError("无效的传感器数据")
        for topic, age, data in frames:
            if (topic not in RTC or not isinstance(data, dict)
                    or (topic == VIDEO_KEY and type(data.get("bytes")) is not int)
                    or not isinstance(age, (int, float)) or not 0 <= age <= 2000):
                raise ValueError("无效的传感器消息")
        self.owner = owner
        now = time.perf_counter()
        self.deadline = now + 4
        try:
            self.rx.put_nowait((now, frames))
        except queue.Full:
            self.overflow += len(frames)

    def update(self, wanted):
        if self.deadline and time.perf_counter() > self.deadline:
            raise RuntimeError("浏览器 WebRTC 已断开")
        try:
            now, frames = self.rx.get(timeout=.05)
        except queue.Empty:
            return
        self.ready = True
        for topic, age, data in frames:
            if topic not in wanted:
                continue
            metric = self.metrics[topic]
            size = data["bytes"] if topic == VIDEO_KEY else len(json.dumps(data, separators=(",", ":")))
            metric.add(size, max(metric.last or 0, now - age / 1000))
            if "motor_state" in data:
                data["motor_state"] = data["motor_state"][:12]
            metric.sample(topic, compact(data))


class BridgeSource(CdrSource):
    """Read exact keys only. The official plugin runs outside the web process."""

    def __init__(self, endpoint, namespace="as2", kind="dds"):
        super().__init__()
        self.relay = {}
        self.allowed = set(BRIDGE)
        import re

        if kind not in ("dds", "ros2dds") or not re.fullmatch(
            r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", namespace
        ):
            raise ValueError("无效的 Zenoh 命名空间或映射")
        import zenoh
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
        self.subs = {}
        self.ready = True
        self.origin = endpoint
        self.last_check = 0
        self.reconnects = 0
        self.had_connection = False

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
        wanted = wanted.intersection(self.allowed)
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
        if self.kind == "dds":
            try:
                raw = unpack(t, raw)
            except Exception as exc:
                self.decode_error(t, exc)
                return
        self.consume(t, raw, now, arrival)

    def topics(self):
        for t, cls in BRIDGE.items():
            endpoints = self.relay.get("publishers", {}).get(t, [])
            yield t, endpoints, dict(
                key=self.key(t), type=name(cls), present=True, supported=t in self.allowed,
                visible=bool(endpoints) if self.relay else None, origin=[self.origin], error="",
            )

    def close(self):
        self.session.close()
