"""Read-only ROS sensor inputs, isolated ROS output, and the official Zenoh bridge."""
import base64
from importlib import import_module
from contextlib import ExitStack
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import time

from profile_as2 import BODY, TOPICS, ros_node, stamp_ns

ROOT = Path(__file__).resolve().parent
HEADER = struct.Struct("<BI")
CHANNELS = [
    (TOPICS[0], "sensor_msgs/msg/PointCloud2"),
    (TOPICS[1], "sensor_msgs/msg/Imu"),
    *BODY.items(),
    ("/lf/bmsstate", "unitree_hg/msg/BmsState"),
    ("/lf/mainboardstate", "unitree_hg/msg/MainBoardState"),
    ("/utlidar/lidar_state", "unitree_go/msg/LidarState"),
    ("/uwbstate", "unitree_go/msg/UwbState"),
    ("/odom", "nav_msgs/msg/Odometry"),
    ("/joint_states", "sensor_msgs/msg/JointState"),
]


def get_message(kind):
    package, _, name = kind.split("/")
    return getattr(import_module(package + ".msg"), name)


def read_sensors(pipe):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data

    # Pace the upstream cloud subscription itself. Dropping frames after DDS
    # reception cannot relieve a backlog on the sensor's Ethernet link.
    scans = 0
    fastest = None
    lag = None

    def sender(index):
        def send(raw):
            nonlocal scans, fastest, lag
            if index == 0:
                scans += 1
            elif index == 1:
                offset = time.monotonic_ns() - stamp_ns(raw)
                fastest = min(fastest, offset) if fastest is not None else offset
                lag = offset - fastest
            pipe.write(HEADER.pack(index, len(raw)))
            pipe.write(raw)
            pipe.flush()
        return send

    with ros_node("as2_bridge_reader") as node:
        for index, (topic, kind) in enumerate(CHANNELS):
            try:
                msg = get_message(kind)
            except (ImportError, AttributeError):
                if index < 2:
                    raise
                print("Missing optional ROS interface", kind, file=sys.stderr)
                continue
            if index:
                node.create_subscription(msg, topic, sender(index), qos_profile_sensor_data, raw=True)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        cloud_type = get_message(CHANNELS[0][1])
        reader = None
        due = time.monotonic() + .7
        while rclpy.ok():
            now = time.monotonic()
            if reader is None and now >= due and lag is not None and lag < 80_000_000:
                before = scans
                reader = node.create_subscription(cloud_type, TOPICS[0], sender(0),
                                                  qos_profile_sensor_data, raw=True)
                due = now + .35
            rclpy.spin_once(node, timeout_sec=.01)
            if reader is not None and (scans > before or now > due + 1):
                node.destroy_subscription(reader)
                reader = None
                due = max(due, time.monotonic() + .1)


def mirror(pipe):
    from std_msgs.msg import String
    if os.environ.get("ROS_DOMAIN_ID") != "67":
        raise RuntimeError("Refusing to publish outside the isolated bridge domain")
    with ros_node("as2_bridge_mirror") as node:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        publishers = {}
        while True:
            header = pipe.read(HEADER.size)
            if not header:
                return
            index, size = HEADER.unpack(header)
            if index >= len(CHANNELS) or not 4 <= size <= 32 * 1024**2:
                raise ValueError("Invalid internal sensor frame")
            raw = pipe.read(size)
            if len(raw) != size:
                raise EOFError("Truncated sensor frame")
            topic, kind = CHANNELS[index]
            sport = topic == "/lf/sportmodestate"
            if index not in publishers:
                publishers[index] = node.create_publisher(
                    String if sport else get_message(kind), "/cdr" + topic if sport else topic, 3)
            publishers[index].publish(String(data=base64.b64encode(raw).decode("ascii")) if sport else raw)


def connected():
    # Only the local 7447 listener is exposed through a trusted SSH forward.
    endpoint = f"0100007F:{7447:04X}"
    with open("/proc/net/tcp") as table:
        return any(row[1] == endpoint and row[3] == "01"
                   for row in map(str.split, table) if len(row) > 3)


def terminate(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def serve():
    env = dict(os.environ, ROS_DOMAIN_ID="67", ROS_LOCALHOST_ONLY="0",
               CYCLONEDDS_URI=(ROOT/"loopback.xml").read_text())
    with ExitStack() as main:
        bridge = subprocess.Popen([ROOT/"zenoh-bridge-dds", "-c", ROOT/"dds.json5"], env=env)
        main.callback(terminate, bridge)
        while bridge.poll() is None:
            if not connected():
                time.sleep(.5)
                continue
            with ExitStack() as session:
                children = []
                rx, tx = os.pipe()
                try:
                    for role, fd, options in (("mirror", rx, env), ("read", tx, os.environ)):
                        child = subprocess.Popen(["bash", ROOT/"bridge-ros.sh", role, str(fd)],
                                                 pass_fds=(fd,), env=options)
                        session.callback(terminate, child)
                        children.append(child)
                finally:
                    os.close(rx)
                    os.close(tx)
                while bridge.poll() is None and connected():
                    if any(p.poll() is not None for p in children):
                        raise RuntimeError("Sensor relay exited")
                    time.sleep(.5)
        raise RuntimeError("Zenoh bridge exited")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        serve()
    elif sys.argv[1] == "read":
        with os.fdopen(int(sys.argv[2]), "wb") as stream:
            read_sensors(stream)
    elif sys.argv[1] == "mirror":
        with os.fdopen(int(sys.argv[2]), "rb") as stream:
            mirror(stream)
