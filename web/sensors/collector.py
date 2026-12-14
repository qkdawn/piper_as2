"""DDS sensor sampling, independent of the web UI, control code or ROS installation."""

import re
import time
from collections import defaultdict
from pathlib import Path
import numpy as np
from .transport import DDS
from .schema import CLOUD, VIDEO, POINT, ROBOT, decode, root
from .quality import Metric, compact
from .cloud import coordinates, point_fields

CACHE = root / ".cache" / "sensors"
LASER_IMU = "rt/utlidar/imu_livox_mid360"
NORMAL = {
    CLOUD,
    LASER_IMU,
    "rt/lf/sportmodestate",
    "rt/lf/lowstate",
    "rt/lf/bmsstate",
    "rt/lf/mainboardstate",
    "rt/utlidar/lidar_state",
    "rt/uwbstate",
}
BENCH_PROFILES = {
    "cloud": {CLOUD},
    "imu": {LASER_IMU},
    "pair": {LASER_IMU, CLOUD},
    "motion": {LASER_IMU, CLOUD, "rt/lf/sportmodestate", "rt/lf/lowstate"},
    "normal": NORMAL,
    "high": NORMAL | {"rt/lowstate", "rt/sportmodestate"},
}
INTERNAL = "192.168.123.161"
JETSON = "192.168.123.18"


def locators(data):
    # Use only numeric DDS locators advertised by the confirmed AS2, never arbitrary peer text.
    return sorted(set(re.findall(r"udp/(192\.168\.123\.161:\d{1,5})@", data)))


def load_peers(path):
    values = locators(Path(path).read_text(encoding="utf-8-sig")) if path else []
    return [v for v in values if 0 < int(v.split(":")[1]) < 65536]


def preview(t, message):
    if ROBOT[t] is POINT:
        fields = point_fields(message)
        values = coordinates(fields, max(1, message.width * message.height), True)
        meta = {
            k: compact(getattr(message, k))
            for k in (
                "header",
                "height",
                "width",
                "fields",
                "point_step",
                "row_step",
                "is_bigendian",
                "is_dense",
            )
        }
        meta.update(
            valid_points=len(values), raw_points=message.width * message.height, columns=values.shape[1]
        )
        if len(values):
            meta.update(min=compact(np.nanmin(values, axis=0)), max=compact(np.nanmax(values, axis=0)))
        for name in ("timestamp", "ring"):
            if name in fields and len(values):
                a = fields[name]
                meta[name + "_range"] = compact([np.min(a), np.max(a)])
        return meta, values
    if t == VIDEO:
        return {
            "time_frame": message.time_frame,
            **{k: len(getattr(message, k)) for k in ("video720p", "video360p", "video180p")},
        }, None
    m = compact(message)
    if "motor_state" in m:
        m["motor_state"] = m["motor_state"][:12]
    return m, None


class Capture:
    def __init__(self, address, mode, peers, selected, domain=0):
        self.dds = DDS(address, mode, peers, [INTERNAL, JETSON], domain)
        self.mode = mode
        self.domain = domain
        self.address = address
        self.selected = set(selected)
        self.metrics = defaultdict(Metric)
        self.clouds = {}
        self.last_decode = {}
        self.observed = {}
        self.last_poll = 0
        self.start = time.perf_counter()
        self.on_cdr = None
        self.on_sample = None
        self.paced = mode == "peer"
        self.pauses = 0
        self.resume_at = 0
        self.last_pause = 0

    def step(self):
        now = time.perf_counter()
        refresh = now >= self.last_poll + 0.5
        if refresh:
            self.dds.discover()
            self.observed.update(self.dds.active)
            self.last_poll = now
        # Overloaded links can deliver valid but increasingly old scans, even
        # with BEST_EFFORT. Temporarily release only the cloud reader so the
        # publisher can catch up. Never change the robot's publication settings.
        pc = self.metrics.get(CLOUD)
        if (
            self.paced
            and pc
            and CLOUD in self.selected
            and CLOUD in self.dds.readers
            and not self.resume_at
            and (
                ((pc.lag or 0) > 0.28 and pc.last > self.last_pause)
                or now - max(pc.last, self.last_pause) > 4
            )
        ):
            self.pauses += 1
            self.resume_at = now + 0.85
            self.last_pause = now
            refresh = True
        if self.resume_at and now >= self.resume_at:
            self.resume_at = 0
            refresh = True
        if refresh:
            self.dds.select(self.selected - {CLOUD} if self.resume_at else self.selected)
        count = 0
        for t, raw, info in self.dds.read():
            count += 1
            now = time.perf_counter()
            metric = self.metrics[t]
            metric.add(len(raw), now)
            if self.on_cdr:
                self.on_cdr(t, raw, info)
            # Count every CDR sample. Bound UI decoding cost for high-rate JointState sources.
            if (
                t in ("rt/lowstate", "rt/lowstate_raw", "rt/sportmodestate")
                and now - self.last_decode.get(t, 0) < 0.02
            ):
                continue
            self.last_decode[t] = now
            try:
                m = decode(ROBOT[t], raw)
                obj, cloud = preview(t, m)
                metric.sample(t, obj)
                if cloud is not None:
                    self.clouds[t] = (metric.n, now, cloud)
                if self.on_sample:
                    self.on_sample(t, m, obj)
            except Exception as exc:
                metric.bad += 1
                metric.issues = [type(exc).__name__ + ": " + str(exc)[:120]]
                metric.preview = {}
        if not count:
            time.sleep(0.001)

    def report(self, full=False):
        now = time.perf_counter()
        return dict(
            interface=self.dds.interface,
            ip=self.address,
            mode=self.mode,
            domain=self.domain,
            cloud_pauses=self.pauses,
            reader_reliable=self.dds.prefer_reliable,
            duration_s=round(now - self.start, 3),
            observed=self.observed if full else self.dds.active,
            errors=self.dds.errors,
            selected=sorted(self.selected),
            metrics={
                t: m.report(now, t in self.dds.readers and t in self.selected, full)
                for t, m in self.metrics.items()
            },
        )
