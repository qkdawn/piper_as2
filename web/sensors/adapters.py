"""Additional input adapters. No ROS/DDS publications."""

import json
import queue
import time
from collections import defaultdict

from .body_record import BODY_TOPICS
from .schema import ROBOT, ros_name
from .quality import Metric, compact

VIDEO_KEY = "webrtc/video"
RTC = {VIDEO_KEY, "rt/lf/sportmodestate", "rt/lf/lowstate", "rt/lf/bmsstate", "rt/lf/mainboardstate"}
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
