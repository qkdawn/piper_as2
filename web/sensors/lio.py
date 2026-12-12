"""Check the Hesai PointCloud2 layout and write isolated, device-clock rosbag2 inputs."""
import math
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


def inspect(reader):
    timing, frames, highest = Timeline(), {}, -1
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


def prepare(folder, dest=None):
    with Reader(folder) as reader:
        report = inspect(reader)
        if dest is None:
            return report
        if not report["continuous"]:
            raise ValueError("incomplete device timeline, export blocked")
        if dest.resolve() == folder.resolve() or folder.resolve() in dest.resolve().parents:
            raise ValueError("choose a separate output")
        with Writer(dest, version=8) as writer:
            channels = {k: writer.add_connection(name, kind, typestore=ROS)
                        for k, (name, kind) in PAIR.items()}
            for topic, arrival, raw, msg in messages(reader):
                stamp = msg.header.stamp
                writer.write(channels[topic], stamp.sec*10**9 + stamp.nanosec, raw)
    return report
