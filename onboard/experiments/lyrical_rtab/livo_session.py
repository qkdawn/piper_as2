"""Feed the Noetic FAST-LIVO2 adapter from the committed AS2MAP recording."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
import json
import os
from pathlib import Path
import select
import sqlite3
import struct
import subprocess
import sys
from types import SimpleNamespace
import uuid

import numpy as np

from livo_config import parameters
from nav_sensors import rigid
import profile_as2

# nav_jt128.POINT. The raw CDR is never modified. Its per-point timestamps
# are relative to scanner boot, while its header is on the recorder clock.
FIELDS = dict(x=(0, 7), y=(4, 7), z=(8, 7), intensity=(12, 7), ring=(16, 4), timestamp=(18, 8))


def environment():
    return {k: v for k, v in os.environ.items() if not k.startswith(("ROS_", "RMW_", "AMENT_", "COLCON_"))
            and k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME",
                          "CONDA_PREFIX", "CMAKE_PREFIX_PATH", "PKG_CONFIG_PATH", "CYCLONEDDS_URI")}


@contextmanager
def recording(folder):
    # Qt/GStreamer and the board's ROS 2 distribution use different Python ABIs.
    path = folder.with_suffix(".camera.sqlite")
    def frames():
        if not path.exists():
            return 0
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.05)) as db:
                return db.execute("SELECT count(*) FROM frames").fetchone()[0] or 0
        except sqlite3.OperationalError:
            return None

    env = dict(environment(), LD_PRELOAD="libgomp.so.1", OPENBLAS_NUM_THREADS="1")
    with ThreadPoolExecutor(max_workers=1) as pool, subprocess.Popen(
            ["/usr/bin/python3", "-Bu", Path(__file__).with_name("livo_camera.py"), path],
            stdin=subprocess.PIPE, env=env) as camera:
        def monitor():
            if camera.wait():
                raise RuntimeError("前置相机录制异常，请检查标定和视频流")
        future = pool.submit(monitor)
        try:
            yield SimpleNamespace(camera=future, clock=None, frames=frames)
        finally:
            camera.stdin.close()
            future.result()


def cloud_bytes(msg, stamp):
    layout = {f.name: (f.offset, f.datatype) for f in msg.fields}
    if (layout != FIELDS or msg.height != 1 or msg.point_step != 26 or msg.row_step != msg.width*26
            or any(f.count != 1 for f in msg.fields)):
        raise ValueError("Unsupported JT128 return format")
    data = bytearray(msg.data)
    times = np.ndarray((msg.width,), "<f8", data, offset=18, strides=(26,))
    times -= times[0].item()
    times += stamp / 1e9
    return data


def camera_batch(path, after, through):
    if not path.exists():
        return None, []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.2)) as db:
            row = db.execute("SELECT doc FROM calibration").fetchone()
            if not row:
                return None, []
            frames = db.execute("SELECT pts_ns,jpeg FROM frames WHERE pts_ns>? AND pts_ns<=? "
                                "ORDER BY pts_ns LIMIT 16", (after, through)).fetchall()
            return json.loads(row[0]), frames
    except sqlite3.OperationalError as exc:
        if not any(reason in str(exc) for reason in ("no such table", "locked", "busy")):
            raise
        return None, []


def start(folder, output, camera):
    root = Path(os.environ["AS2_LIVO_ROOT"])
    source = dict(recording=folder.name, calibration=camera, offset_ns=camera["offset_ns"], clock=None)
    (output/"source.json").write_text(json.dumps(source, allow_nan=False))
    config = parameters(SimpleNamespace(mount=rigid(camera["body_from_optical"]), doc=camera))
    config["as2"] = dict(model=camera["model"], intrinsics=list(map(float, camera["intrinsics"])),
                         distortion=list(map(float, camera["distortion"])))
    (output/"as2.yaml").write_text(json.dumps(config, allow_nan=False))
    spool = Path("maps", folder.name+".rgb").resolve()
    spool.mkdir()
    env = dict(environment(), AS2_RGB_DIR=str(spool), PATH="/usr/local/bin:/usr/bin:/bin")
    return subprocess.Popen(["/bin/bash", "run.sh", output.resolve(), "--pipe", "--rgb"],
                            cwd=root, env=env, stdin=subprocess.PIPE)


def feed(folder, output, camera, process):
    import lio_session
    from preview import batches

    streams = {name: [] for name in profile_as2.TOPICS}
    path = folder.with_suffix(".camera.sqlite")
    rows = batches(folder)
    last_pts = images_sent = 0
    closed = False
    pipe = process.stdin
    while True:
        if process.poll() is not None:
            raise RuntimeError("FAST-LIVO2 提前退出，原始录包仍由采集进程保存")
        if not closed and select.select([sys.stdin], [], [], 0)[0]:
            if sys.stdin.buffer.read(1) != b"1":
                raise RuntimeError("采集意外中断")
            closed = True

        # Each reader advances independently. The native synchronizer cuts the
        # LiDAR/IMU queues at exposure boundaries, not at database commit times.
        batch = next(rows)
        for row in batch:
            msg = lio_session.validate(streams, *row)
            stamp = streams[row[1]][-1][0]
            if row[1] == profile_as2.TOPICS[0]:
                points = cloud_bytes(msg, stamp)
                pipe.write(struct.pack("<cQI", b"C", stamp, msg.width))
                pipe.write(points)
            else:
                a, w = msg.linear_acceleration, msg.angular_velocity
                pipe.write(struct.pack("<cQ6d", b"I", stamp, a.x, a.y, a.z, w.x, w.y, w.z))
        # Keep future images compressed on disk while the mapper catches up.
        # After the last database row, offer the remaining tail to the native
        # synchronizer too. Only it decides which exposures have sensor coverage.
        through = min((items[-1][3] if items else 0) for items in streams.values()) - camera["offset_ns"]
        if closed and not batch:
            through = 2**63-1
        _, images = camera_batch(path, last_pts, through)
        for pts, jpeg in images:
            pipe.write(struct.pack("<cQI", b"J", pts+camera["offset_ns"], len(jpeg)))
            pipe.write(jpeg)
            last_pts = pts
            images_sent += 1
        pipe.flush()
        if not batch and not images:
            if closed:
                break
            select.select([sys.stdin], [], [], .02)
    _, counts = profile_as2.verify_bag(folder)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        recorded, = db.execute("SELECT count(*) FROM frames").fetchone()
    if (any(len(rows) != counts[key] for key, rows in streams.items())
            or images_sent != recorded or not last_pts):
        raise ValueError("FAST-LIVO2 输入与录包不一致")
    lio_session.covered(streams)
    pipe.write(b"E")
    pipe.close()
    if process.wait() or not (output/"result/complete").is_file():
        raise RuntimeError("FAST-LIVO2 没有完成真彩建图")
    return counts[profile_as2.TOPICS[0]]


def run(folder, scans):
    from livo_survey import pairs

    camera = None
    while camera is None:
        camera, _ = camera_batch(folder.with_suffix(".camera.sqlite"), 0, 0)
        if camera is None and select.select([sys.stdin], [], [], .05)[0]:
            raise RuntimeError("没有收到前置相机标定")
    output = Path("maps") / (folder.name+"-"+uuid.uuid4().hex[:8])
    output.mkdir()
    with start(folder, output, camera) as proc:
        try:
            count = feed(folder, output, camera, proc)
        finally:
            with suppress(BrokenPipeError):
                proc.stdin.close()

    # Only completed deskewed sweeps enter the navigation map. The higher-rate
    # pose sequence and full native RGB messages stay alongside it for viewing.
    poses = []
    for row, xyz in pairs(output/"result"):
        if xyz is not None:
            poses.append(row)
            scans.collect(row[0], xyz)
    return output, poses, count
