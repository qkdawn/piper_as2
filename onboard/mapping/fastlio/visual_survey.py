"""Opt-in AS2 front RTP camera recording and calibrated RTAB-Map observations."""
from bisect import bisect_left
from contextlib import contextmanager, closing
import json
from pathlib import Path
import sqlite3
import struct
import threading
import time

import numpy as np

CONFIG = Path("config/visual-survey.json")


def calibration(doc):
    import cv2
    from nav_sensors import rigid
    w, h = doc["size"]
    fx, fy, cx, cy = doc["intrinsics"]
    d = np.asarray(doc["distortion"], dtype=float)
    if (type(w) is not int or type(h) is not int or (w, h) != (1280, 720) or not np.isfinite([fx, fy, cx, cy]).all()
            or min(fx, fy) <= 0 or not (0 <= cx < w and 0 <= cy < h)
            or not np.isfinite(d).all() or type(doc["offset_ns"]) is not int
            or type(doc["max_skew_ns"]) is not int or doc["max_skew_ns"] < 0):
        raise ValueError("Invalid AS2 video calibration or timestamp parameters")
    k = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.]], dtype=float)
    if doc["model"] == "fisheye" and d.shape == (4,):
        rectify = cv2.fisheye.initUndistortRectifyMap
    elif doc["model"] == "plumb_bob" and d.shape in ((4,), (5,), (8,)):
        rectify = cv2.initUndistortRectifyMap
    else:
        raise ValueError("Unsupported AS2 distortion model")
    return rigid(doc["body_from_optical"]), rectify(k, d, np.eye(3), k, (w,h), cv2.CV_32FC1)


def capture(path, doc, stop):
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
    Gst.init(None)
    pipe = Gst.parse_launch(
        "udpsrc address=230.1.1.1 port=1720 multicast-iface=eth0 "
        "! application/x-rtp,media=video,encoding-name=H264,clock-rate=90000 "
        "! rtph264depay ! h264parse ! avdec_h264 ! videoconvert ! jpegenc "
        "! appsink name=frames sync=false max-buffers=1 drop=true")
    sink = pipe.get_by_name("frames")
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE calibration(doc TEXT)")
        db.execute("INSERT INTO calibration VALUES(?)", (json.dumps(doc),))
        db.execute("CREATE TABLE frames(pts_ns INTEGER PRIMARY KEY, jpeg BLOB)")
        db.commit()
        try:
            pipe.set_state(Gst.State.PLAYING)
            while not stop.is_set():
                sample = sink.emit("try-pull-sample", Gst.SECOND // 10)
                if not sample:
                    error = pipe.get_bus().pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
                    if error:
                        raise RuntimeError("AS2 RTP stream stopped: " + str(error))
                    continue
                buf = sample.get_buffer()
                if buf.pts == Gst.CLOCK_TIME_NONE:
                    raise ValueError("Missing camera PTS")
                running = sample.get_segment().to_running_time(Gst.Format.TIME, buf.pts)
                if running == Gst.CLOCK_TIME_NONE:
                    raise ValueError("Invalid camera segment")
                # Pipeline presentation time on the Orin wall clock, not exposure time.
                elapsed = pipe.get_clock().get_time() - pipe.get_base_time()
                stamp = time.time_ns() - elapsed + running
                db.execute("INSERT INTO frames VALUES(?,?)",
                           (stamp, buf.extract_dup(0, buf.get_size())))
                db.commit()
        finally:
            pipe.set_state(Gst.State.NULL)
        if not db.execute("SELECT 1 FROM frames LIMIT 1").fetchone():
            raise RuntimeError("No AS2 front camera frames recorded")


@contextmanager
def recording(folder):
    if not CONFIG.exists():
        yield
        return
    from concurrent.futures import ThreadPoolExecutor
    doc = json.loads(CONFIG.read_bytes())
    if doc.get("capture_only") is not True:
        calibration(doc)
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(capture, folder.with_suffix(".camera.sqlite"), doc, stop)
        try:
            yield task
        finally:
            stop.set()
            task.result()


def project(scan, image, transform, intrinsics, field=None):
    """Return metric optical Z and a packed BGR + observation flag per laser return."""
    fx, fy, cx, cy = intrinsics
    h, w = image.shape[:2]
    camera = (scan - transform[:,3]) @ transform[:,:3]
    index = np.flatnonzero(camera[:,2] > 0)
    x, y, z = camera[index].T
    u, v = np.rint(fx*x/z + cx), np.rint(fy*y/z + cy)
    valid = (u >= 0) & (u < w) & (v >= 0) & (v < h)
    index = index[valid]
    pixels = v[valid].astype(int)*w + u[valid].astype(int)
    depth = np.full(h*w, np.inf, dtype="<f4")
    distances = z[valid].astype("<f4")
    np.minimum.at(depth, pixels, distances)
    if field is not None:
        depth[~field.ravel()] = np.inf
    visible = distances == depth[pixels]
    colors = np.zeros((len(scan),4), dtype=np.uint8)
    colors[index[visible],:3] = image.reshape(-1,3)[pixels[visible]]
    colors[index[visible],3] = 1
    depth[~np.isfinite(depth)] = 0
    return depth.reshape(h,w), colors


class Camera:
    def __init__(self, path):
        self.uri = path.resolve().as_uri()+"?mode=ro&immutable=1"
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            self.doc = json.loads(db.execute("SELECT doc FROM calibration").fetchone()[0])
            self.times = [r[0] for r in db.execute("SELECT pts_ns FROM frames ORDER BY pts_ns")]
        if not self.times:
            raise ValueError("Empty camera recording")
        override = path.with_suffix(".json")
        if override.is_file():
            self.doc = json.loads(override.read_bytes())
        if self.doc.get("capture_only") is True:
            raise ValueError("Calibration capture only, missing " + override.name)
        self.mount, self.maps = calibration(self.doc)
        w, h = self.doc["size"]
        u, v = self.maps
        self.valid = (u >= 0) & (u <= w-1) & (v >= 0) & (v <= h-1)
        self.max_skew = 0
        self.matches = []
        self.counts = []

    def match(self, ns):
        target = ns - self.doc["offset_ns"]
        i = bisect_left(self.times, target)
        pts = min(self.times[max(0,i-1):i+1], key=lambda t: abs(target-t))
        skew = abs(pts-target)
        if skew > self.doc["max_skew_ns"]:
            raise ValueError(f"Camera skew {skew} ns at {ns} exceeds calibration")
        return pts, pts-target

    def write(self, stream, root, ns, scan, tilt):
        import cv2
        pts, residual = self.match(ns)
        self.max_skew = max(self.max_skew, abs(residual))
        self.matches.append((ns, pts, residual))
        self.counts.append(len(scan))
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            raw, = db.execute("SELECT jpeg FROM frames WHERE pts_ns=?", (pts,)).fetchone()
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None or list(image.shape[1::-1]) != self.doc["size"]:
            raise ValueError("Unexpected camera resolution")
        image = cv2.remap(image, *self.maps, cv2.INTER_LINEAR)
        transform = tilt @ self.mount[:3]
        intrinsics = self.doc["intrinsics"]
        depth, colors = project(scan, image, transform, intrinsics, self.valid)
        with (root/"colors.bin").open("ab") as f:
            colors.tofile(f)
        stream.write(struct.pack("<2I4d", *self.doc["size"], *intrinsics))
        stream.write(transform.astype("<f4").tobytes())
        stream.write(image.tobytes())
        stream.write(depth.tobytes())
