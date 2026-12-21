"""Stream committed AS2 camera/IMU observations to the standalone OpenVINS adapter."""
from collections import deque
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import struct
import subprocess

import numpy as np

WORKER = Path(__file__).with_name("camera_clock")


def imu_rows(file, cursor):
    from profile_as2 import TOPICS, stamp_ns
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Imu
    with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT m.id,m.data FROM messages m JOIN topics t ON m.topic_id=t.id "
                          "WHERE m.id>? AND t.name=? AND t.type='sensor_msgs/msg/Imu' ORDER BY m.id",
                          (cursor, TOPICS[1])).fetchall()
    for index, raw in rows:
        msg = deserialize_message(raw, Imu)
        if msg.header.frame_id != "hesai_lidar":
            raise ValueError("OpenVINS needs the same IMU frame as FAST-LIO")
        w, a = msg.angular_velocity, msg.linear_acceleration
        values = (w.x, w.y, w.z, a.x, a.y, a.z)
        if not all(math.isfinite(x) for x in values):
            raise ValueError("Invalid IMU sample during clock calibration")
        yield index, (stamp_ns(raw), *values)


class Stream:
    def __init__(self, worker, doc, mount, maps):
        self.worker = worker
        self.offset = doc.get("offset_ns", 0)
        self.calibrate = doc.get("calibrate_camera", False)
        self.maps = maps
        self.origin = self.last_imu = None
        self.pending = deque()
        self.cursor = self.pts = -1
        self.latest = None
        worker.stdin.write(struct.pack("<17d", *doc["intrinsics"], *mount[:3].ravel(), self.offset*1e-9))
        if self.calibrate:
            # OpenVINS must see the original lens distortion to estimate it.
            worker.stdin.write(struct.pack("<4d", *doc["distortion"]))
            worker.stdin.write(bytes(1280*720))
        else:
            u, v = maps
            invalid = (u < 0) | (u > 1279) | (v < 0) | (v > 719)
            worker.stdin.write((invalid.astype(np.uint8)*255).tobytes())

    def feed(self, pts, jpeg):
        import cv2
        target = pts + self.offset
        if target < self.origin:
            return None
        packet = bytearray()
        while self.pending and (self.last_imu is None or self.last_imu <= target):
            stamp, *values = self.pending.popleft()
            self.last_imu = stamp
            packet.extend(struct.pack("<7d", (stamp-self.origin)*1e-9, *values))
        image = cv2.imdecode(np.frombuffer(jpeg,np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None or image.shape != (720,1280):
            raise ValueError("Invalid OpenVINS camera frame")
        if not self.calibrate:
            image = cv2.remap(image, *self.maps, cv2.INTER_LINEAR)
        pipe = self.worker.stdin
        pipe.write(struct.pack("<dI", (pts-self.origin)*1e-9, len(packet)//56))
        pipe.write(packet)
        pipe.write(image.tobytes())
        pipe.flush()
        layout = struct.Struct("<18d" if self.calibrate else "<3d")
        raw = self.worker.stdout.read(layout.size)
        if len(raw) != layout.size:
            raise RuntimeError("OpenVINS stopped before returning its calibration")
        ready, dt, sigma, *geometry = layout.unpack(raw)
        if not all(map(math.isfinite, (dt, sigma, *geometry))):
            raise ValueError("Nonfinite OpenVINS calibration")
        self.offset = round(dt*1e9)
        self.latest = dict(pts_ns=pts, initialized=bool(ready), offset_ns=self.offset,
                           sigma_ns=round(sigma*1e9))
        if self.calibrate:
            self.latest["camera"] = dict(intrinsics=geometry[:4], distortion=geometry[4:8],
                                         body_from_optical=geometry[8:])
        return self.latest

    def update(self, file, video, log, session):
        try:
            for self.cursor, row in imu_rows(file, self.cursor):
                if self.origin is None:
                    self.origin = row[0]
                prev = self.pending[-1][0] if self.pending else self.last_imu
                if prev is not None and row[0] <= prev:
                    raise ValueError("Non-increasing OpenVINS IMU time")
                self.pending.append(row)
            if not self.pending:
                return
            uri = video.resolve().as_uri()+"?mode=ro"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                stamps = db.execute("SELECT pts_ns FROM frames WHERE pts_ns>? ORDER BY pts_ns",
                                    (self.pts,)).fetchall()
                for pts, in stamps:
                    if not self.pending or self.pending[-1][0] <= pts+self.offset:
                        break
                    jpeg, = db.execute("SELECT jpeg FROM frames WHERE pts_ns=?", (pts,)).fetchone()
                    estimate = self.feed(pts, jpeg)
                    if estimate:
                        session.clock = estimate
                        print(json.dumps(estimate), file=log, flush=True)
                    self.pts = pts
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise


def estimate(folder, doc, mount, maps, wake, done, session):
    video = folder.with_suffix(".camera.sqlite")
    log_path = folder.with_suffix(".clock.jsonl")
    args = [WORKER, "--fisheye"] if doc.get("calibrate_camera") else [WORKER]
    with log_path.open("x") as log, subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env=dict(os.environ, LD_LIBRARY_PATH="")) as proc:
        stream = Stream(proc, doc, mount, maps)
        while True:
            wake.wait()
            wake.clear()
            final = done.is_set()
            file = next(folder.glob("*.db3"), None)
            if file and video.exists():
                stream.update(file, video, log, session)
            if final:
                break
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("OpenVINS camera clock process failed")
        print(json.dumps(dict(final=stream.latest, calibration=doc)), file=log, flush=True)


def result(video, doc):
    path = video.with_suffix("").with_suffix(".clock.jsonl")
    with path.open() as log:
        tail = deque(log, maxlen=1)
    last = json.loads(tail[0]) if tail else {}
    if last.get("calibration") != doc:
        raise ValueError("Missing completed OpenVINS estimate matching this calibration")
    if not last.get("final") or not last["final"]["initialized"]:
        raise ValueError("OpenVINS did not initialize from this recording")
    if doc.get("calibrate_camera") and not last["final"].get("camera"):
        raise ValueError("Missing OpenVINS camera geometry")
    return last["final"]
