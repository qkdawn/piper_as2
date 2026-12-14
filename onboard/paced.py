"""Record complete scans at a bounded cadence while keeping the IMU reader active."""
from copy import copy
import json
from pathlib import Path
import signal
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections import deque

from profile_as2 import BODY, OPTIONAL, TOPICS, observe, finish_stream


def caught_up(imu):
    """Allow the raw publisher to drain before requesting another scan."""
    return (imu['end']-imu['first']) - (imu['last']-imu['start']) < 80000000


def type_store(body):
    from rosbags.typesys import Stores, get_typestore, get_types_from_msg
    store = get_typestore(Stores.ROS2_FOXY)
    if body:
        from ament_index_python.packages import get_package_share_directory
        definitions = {}
        for package in {kind.split('/')[0] for kind in BODY.values()}:
            folder = Path(get_package_share_directory(package)) / 'msg'
            for path in folder.glob('*.msg'):
                definitions.update(get_types_from_msg(path.read_text(), f'{package}/msg/{path.stem}'))
        store.register(definitions)
    return store


class Bag:
    """Keep paced subscriptions, delegate SQLite and ROS metadata to rosbags."""
    def __init__(self, folder, body=False):
        from inspect import signature
        from rosbags.rosbag2 import Writer
        self.folder = folder
        self.store = type_store(body)
        self.topics = dict(zip(TOPICS, ('sensor_msgs/msg/PointCloud2', 'sensor_msgs/msg/Imu')))
        if body:
            self.topics.update(BODY)
        self.required = tuple(self.topics)
        if body:
            self.topics.update(OPTIONAL)
        self.names = tuple(self.topics)
        self.connections = {}
        # Foxy uses rosbags 0.9, before the metadata version argument.
        self.writer = Writer(folder, version=8) if "version" in signature(Writer).parameters else Writer(folder)
        self.writer.open()

    def add(self, idx, arrival, raw):
        topic = self.names[idx]
        if topic not in self.connections:
            self.connections[topic] = self.writer.add_connection(
                topic, self.topics[topic], typestore=self.store)
        self.writer.write(self.connections[topic], arrival, raw)

    def close(self):
        self.writer.close()
        from rosbags.rosbag2 import Reader
        with Reader(self.folder) as reader:
            counts = {c.topic: c.msgcount for c in reader.connections}
        if any(counts.get(name, 0) < 2 for name in self.required):
            raise ValueError('missing required stream, partial bag retained')


def main(folder, body=False):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Imu, PointCloud2
    rclpy.init()
    node = rclpy.create_node('as2_paced_rx', enable_rosout=False, start_parameter_services=False)
    stop = False
    def interrupt(*_):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGINT, interrupt)
    writer = ThreadPoolExecutor(max_workers=1)
    bag = writer.submit(Bag, folder, body).result()
    pending = deque()
    seen = {}
    start = time.monotonic_ns()
    epoch = time.time_ns()-start
    def receive(idx, raw):
        now = time.monotonic_ns()
        if raw[:2] != b'\x00\x01':
            raise ValueError('unexpected CDR encoding')
        if idx < 2:
            sec, ns = struct.unpack_from('<iI', raw, 4)
            if sec < 0 or ns >= 10**9:
                raise ValueError('unexpected CDR clock')
            observe(seen, ('cloud','imu')[idx], sec*10**9+ns, now, len(raw))
        else:
            # LowState starts with a version, not a ROS Header. Preserve bytes verbatim.
            topic = bag.names[idx]
            observe(seen, topic, now, now, len(raw))
        while pending and pending[0].done():
            pending.popleft().result()
        if len(pending) >= 256:
            raise RuntimeError('disk backlog: stopping capture')
        pending.append(writer.submit(bag.add, idx, epoch+now, raw))

    try:
        qos = copy(qos_profile_sensor_data)
        qos.depth = 256
        node.create_subscription(Imu, TOPICS[1], lambda raw: receive(1, raw), qos, raw=True)
        if body:
            from rosidl_runtime_py.utilities import get_message
            from rclpy.qos import QoSProfile, QoSDurabilityPolicy
            def callback(index):
                return lambda raw: receive(index, raw)
            for idx, (topic, kind) in enumerate([*BODY.items(), *OPTIONAL.items()], start=2):
                settings = qos_profile_sensor_data
                if topic == '/tf_static':
                    settings = QoSProfile(depth=32, durability=QoSDurabilityPolicy.TRANSIENT_LOCAL)
                node.create_subscription(get_message(kind), topic,
                                         callback(idx), settings, raw=True)
        scan = None
        due = start + 700000000
        while not stop and rclpy.ok():
            now = time.monotonic_ns()
            if scan is None and now >= due and 'imu' in seen and caught_up(seen['imu']):
                before = seen.get('cloud', {}).get('count', 0)
                scan = node.create_subscription(PointCloud2, TOPICS[0], lambda raw: receive(0, raw),
                                                qos_profile_sensor_data, raw=True)
                due = now + 200000000
            rclpy.spin_once(node, timeout_sec=.005)
            if scan is not None and seen.get('cloud', {}).get('count', 0) > before:
                node.destroy_subscription(scan)
                scan = None
                due = max(due, time.monotonic_ns() + 55000000)
        for task in pending:
            task.result()
        writer.submit(bag.close).result()
        for key, row in seen.items():
            finish_stream(row)
            if key in BODY or key in OPTIONAL:
                seen[key] = {k: row[k] for k in ('count','arrival_hz','max_arrival_gap_ms','payload_bytes')}
                seen[key]['clock'] = 'arrival_only'
        print(json.dumps(seen), flush=True)
    finally:
        writer.shutdown(wait=True)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main(Path(sys.argv[1]), sys.argv[2:] == ['body'])
