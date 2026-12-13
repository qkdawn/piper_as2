"""Check the Hesai PointCloud2 layout and write isolated, device-clock rosbag2 inputs."""
import math
from bisect import bisect_left
from heapq import merge
import numpy as np
from rosbags.rosbag2 import Reader, Writer
from .bag_quality import CLOUD_TOPIC, IMU_TOPIC, Timeline, timestamps
from .schema import ROS

PAIR = {CLOUD_TOPIC: ("/lidar_points", "sensor_msgs/msg/PointCloud2"),
        IMU_TOPIC: ("/lidar_imu", "sensor_msgs/msg/Imu")}


def scan_layout(msg):
    t = timestamps(msg).ravel()
    if np.any(np.diff(t) < 0):
        raise ValueError("backwards point time")
    fields = {f.name: f for f in msg.fields}
    expected = dict(x=7, y=7, z=7, intensity=7, ring=4, timestamp=8)
    used = set()
    for name, datatype in expected.items():
        f = fields.get(name)
        if (not f or f.datatype != datatype or f.count != 1 or
                sum(field.name == name for field in msg.fields) != 1):
            raise ValueError("unexpected field: " + name)
        indices = set(range(f.offset, f.offset+{4: 2, 7: 4, 8: 8}[datatype]))
        if used & indices or min(indices) < 0 or max(indices) >= msg.point_step:
            raise ValueError("invalid or overlapping field: " + name)
        used |= indices
    if msg.is_bigendian:
        raise ValueError("require little endian for this target")
    ring = np.ndarray((msg.height, msg.width), dtype="<u2", buffer=msg.data,
                      offset=fields["ring"].offset, strides=(msg.row_step, msg.point_step))
    return int(ring.max())


def messages(reader):
    for c, arrival, raw in reader.messages():
        if c.topic not in PAIR:
            continue
        if PAIR[c.topic][1] != c.msgtype or c.ext.serialization_format != "cdr":
            raise ValueError("unexpected message type")
        msg = ROS.deserialize_cdr(raw, c.msgtype)
        yield c.topic, arrival, raw, msg


def inspect(reader, timing=None):
    timing, frames, highest = timing or Timeline(), {}, -1
    for topic, arrival, raw, msg in messages(reader):
        frame = msg.header.frame_id
        if not frame or frame != frames.setdefault(topic, frame):
            raise ValueError("missing or changed sensor frame")
        if topic == CLOUD_TOPIC:
            highest = max(highest, scan_layout(msg))
        else:
            for vector in (msg.linear_acceleration, msg.angular_velocity):
                if not all(math.isfinite(v) for v in (vector.x, vector.y, vector.z)):
                    raise ValueError("invalid IMU")
        timing.add(topic, arrival, msg)
    q = timing.report()
    return dict(frames=frames, max_ring=highest, cloud=q["cloud"]["count"], imu=q["imu"]["count"],
                covered=q["covered"], continuous=q["continuous"], calibration_verified=False)


def pair_offsets(scans, imu):
    """Compare clock domains using the same nearest IMU sample at each scan start."""
    stamps = [r["device_ns"] for r in imu]
    offsets = []
    for scan in scans:
        start = scan["point_range_ns"][0]
        i = bisect_left(stamps, start)
        match = min(imu[max(0, i-1):i+1], key=lambda r: abs(r["device_ns"]-start))
        offsets.append((start-match["device_ns"], scan["arrival_ns"]-match["arrival_ns"]))
    device, arrival = np.asarray(offsets, dtype=float).T / 1e6
    return dict(median_device_ms=float(np.median(device)), max_abs_device_ms=float(np.abs(device).max()),
                median_arrival_ms=float(np.median(arrival)))


def aligned_window(q):
    """Only discard unbracketed boundary scans. Never bridge internal gaps."""
    scans = q["cloud"]["frames"]
    keep = [r for r in scans if r["imu_covered"]]
    if len(keep) < 2 or keep[-1]["index"] - keep[0]["index"] + 1 != len(keep):
        raise ValueError("incomplete IMU coverage")
    for issue in q["issues"]:
        for reason in issue["reasons"]:
            if not reason.startswith("arrival_") and reason != "imu_unbracketed":
                raise ValueError("incomplete device timeline: " + reason)
    for row in scans:
        lo, hi = row["point_range_ns"]
        if (abs(lo-row["device_ns"]) > 1_000_000 or hi-lo >= 150_000_000
                or (row["device_delta_ms"] or 0) > 150):
            raise ValueError("unexpected scan timing")
    return dict(first=keep[0]["index"], last=keep[-1]["index"], scans=len(keep),
                scan_start_minus_nearest_imu=pair_offsets(keep, q["imu"]["frames"]),
                dropped=len(scans)-len(keep), max_imu_gap_ms=max(r["imu_max_delta_ms"] for r in keep),
                span_ns=keep[-1]["point_range_ns"][1]-keep[0]["point_range_ns"][0])


def ordered(folder, topic, window):
    # Independent cursors keep only one pending packet per stream in memory.
    with Reader(folder) as reader:
        channels = [c for c in reader.connections if c.topic == topic]
        for i, (c, _, raw) in enumerate(reader.messages(connections=channels), 1):
            if topic == CLOUD_TOPIC and not window["first"] <= i <= window["last"]:
                continue
            stamp = ROS.deserialize_cdr(raw, c.msgtype).header.stamp
            yield stamp.sec*10**9 + stamp.nanosec, topic, raw


def prepare(folder, dest=None, *, trim_edges=False):
    timing = Timeline()
    with Reader(folder) as reader:
        report = inspect(reader, timing)
        if trim_edges:
            report["window"] = aligned_window(timing.report())
        if dest is None:
            return report
        if not trim_edges and not report["continuous"]:
            raise ValueError("incomplete device timeline, export blocked")
        if dest.resolve() == folder.resolve() or folder.resolve() in dest.resolve().parents:
            raise ValueError("choose a separate output")
        with Writer(dest, version=8) as writer:
            channels = {k: writer.add_connection(name, kind, typestore=ROS)
                        for k, (name, kind) in PAIR.items()}
            window = report.get("window", {"first": 1, "last": report["cloud"]})
            streams = [ordered(folder, k, window) for k in (IMU_TOPIC, CLOUD_TOPIC)]
            for stamp, topic, raw in merge(*streams, key=lambda item: item[0]):
                writer.write(channels[topic], stamp, raw)
    return report
