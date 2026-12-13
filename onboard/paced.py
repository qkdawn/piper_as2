"""Record complete scans at a bounded cadence while keeping the IMU reader active."""
from copy import copy
import json
from pathlib import Path
import signal
import sqlite3
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections import deque

import yaml
from profile_as2 import TOPICS, observe, finish_stream


def caught_up(imu):
    """Allow the raw publisher to drain before requesting another scan."""
    return (imu['end']-imu['first']) - (imu['last']-imu['start']) < 80000000


class Bag:
    def __init__(self, folder):
        folder.mkdir()
        self.folder = folder
        self.filename = folder.name + '_0.db3'
        self.db = sqlite3.connect(folder / self.filename)
        self.db.executescript("""
        CREATE TABLE topics(id INTEGER PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,
            serialization_format TEXT NOT NULL,offered_qos_profiles TEXT NOT NULL);
        CREATE TABLE messages(id INTEGER PRIMARY KEY,topic_id INTEGER NOT NULL,
            timestamp INTEGER NOT NULL,data BLOB NOT NULL);
        CREATE INDEX timestamp_idx ON messages(timestamp ASC);
        """)
        self.channels = []
        for i, kind in enumerate(['PointCloud2', 'Imu']):
            meta = dict(name=TOPICS[i], type='sensor_msgs/msg/'+kind,
                        serialization_format='cdr', offered_qos_profiles='')
            self.channels.append(dict(topic_metadata=meta, message_count=0))
            self.db.execute('INSERT INTO topics VALUES(?,?,?,?,?)', (i+1, *meta.values()))
        self.first = None
        self.last = None

    def add(self, idx, arrival, raw):
        if self.first is None:
            self.first = arrival
        self.last = arrival
        self.db.execute('INSERT INTO messages(topic_id,timestamp,data) VALUES(?,?,?)',
                        (idx+1, arrival, raw))
        self.channels[idx]['message_count'] += 1
        if idx == 0 and self.channels[idx]['message_count'] % 5 == 0:
            self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()
        counts = [c['message_count'] for c in self.channels]
        if min(counts) < 2:
            raise ValueError('missing sensor stream')
        info = dict(version=4, storage_identifier='sqlite3', relative_file_paths=[self.filename],
                    duration=dict(nanoseconds=self.last-self.first),
                    starting_time=dict(nanoseconds_since_epoch=self.first),
                    message_count=sum(counts), topics_with_message_count=self.channels,
                    compression_format='', compression_mode='')
        (self.folder/'metadata.yaml').write_text(yaml.safe_dump(dict(rosbag2_bagfile_information=info)))


def main(folder):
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
    bag = writer.submit(Bag, folder).result()
    pending = deque()
    seen = {}
    start = time.monotonic_ns()
    epoch = time.time_ns()-start
    def receive(idx, raw):
        now = time.monotonic_ns()
        sec, ns = struct.unpack_from('<iI', raw, 4)
        if sec < 0 or ns >= 10**9 or raw[:2] != b'\x00\x01':
            raise ValueError('unexpected CDR clock')
        observe(seen, ('cloud','imu')[idx], sec*10**9+ns, now, len(raw))
        while pending and pending[0].done():
            pending.popleft().result()
        if len(pending) >= 256:
            raise RuntimeError('disk backlog: stopping capture')
        pending.append(writer.submit(bag.add, idx, epoch+now, raw))

    qos = copy(qos_profile_sensor_data)
    qos.depth = 256
    node.create_subscription(Imu, TOPICS[1], lambda raw: receive(1, raw), qos, raw=True)
    scan = None
    due = start + 700000000
    try:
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
        for row in seen.values():
            finish_stream(row)
        print(json.dumps(seen), flush=True)
    finally:
        writer.shutdown(wait=True)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main(Path(sys.argv[1]))
