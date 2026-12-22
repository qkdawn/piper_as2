"""One isolated FAST-LIO run, fed from the recorder's committed sensor messages."""
from collections import deque
from contextlib import closing
from pathlib import Path
import sqlite3
import select
import sys
import time

import numpy as np

import profile_as2
from preview import Snapshot, batches
import lio_session


class BodyScans:
    """Keep deskewed scans on disk until the camera calibration is final."""
    def __init__(self, stream):
        self.stream = stream
        self.stamps = []

    def collect(self, stamp, value):
        self.stamps.append(stamp)
        np.save(self.stream, value, allow_pickle=False)

    def transfer(self, poses, survey):
        if not poses or self.stamps != [row[0] for row in poses]:
            raise ValueError('Incomplete live FAST-LIO cloud/pose pairs')
        self.stream.seek(0)
        for row in poses:
            survey.collect(row[0], 0, row)
            survey.collect(row[0], 1, np.load(self.stream, allow_pickle=False))


class LiveInput:
    def __init__(self, folder):
        self.folder = folder
        self.latest = None
        self.streams = {topic: [] for topic in profile_as2.TOPICS}
        self.pending = deque()
        self.sent = []
        self.last = None

    def push(self, row, pubs):
        _, topic, _, raw = row
        cloud, imu = profile_as2.TOPICS
        if topic not in self.streams:
            raise ValueError('Unexpected live topic')
        lio_session.validate(self.streams, *row)
        if topic == cloud:
            # Keep only the newest raw cloud in RAM if the IMU falls behind.
            self.pending.append(self.streams[cloud][-1])
            self.latest = raw
        else:
            pubs[imu].publish(raw)
        # Wait for IMU data beyond the end of each scan.
        times = self.streams[imu]
        while self.pending and times and self.pending[0][3] < times[-1][0]:
            row = self.pending.popleft()
            if lio_session.imu_covers(row, times):
                start, _, idx, _ = row
                scan = self.latest
                if self.pending:
                    path, = self.folder.glob('*.db3')
                    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
                        scan, = db.execute('SELECT data FROM messages WHERE id=?', (idx,)).fetchone()
                pubs[cloud].publish(scan)
                self.last = start
                self.sent.append(idx)

    def complete(self, counts):
        if any(len(rows) != counts[t] for t, rows in self.streams.items()):
            raise ValueError('Live sensor counts differ from closed bag')
        clouds = lio_session.covered(self.streams)
        if self.sent != [row[2] for row in clouds]:
            raise ValueError('Incomplete live FAST-LIO input')


def run(folder, scans):
    snapshot = Snapshot(Path('logs') / (folder.name + '.oct'))
    source = LiveInput(folder)

    def feed(pubs, proc):
        closed = False
        batches_iter = batches(folder)
        while True:
            if proc.poll() is not None:
                raise RuntimeError('FAST-LIO exited during mapping')
            if not closed and select.select([sys.stdin], [], [], 0)[0]:
                # The parent signals only after the recorder and camera have closed.
                if sys.stdin.buffer.read(1) != b'1':
                    raise SystemExit('Capture interrupted')
                closed = True
            rows = next(batches_iter)
            for row in rows:
                source.push(row, pubs)
                lio_session.rclpy.spin_once(node, timeout_sec=0.)
            if not rows:
                if closed:
                    break
                lio_session.rclpy.spin_once(node, timeout_sec=.04)
        # Check counts after FAST-LIO has drained, outside the DDS callback loop.
        if source.last is None:
            raise ValueError('No IMU-covered live scans')
        # Do not save a prefix when the mapper is still catching up.
        until = time.monotonic() + 30
        while not scans.stamps or scans.stamps[-1] < source.last:
            if proc.poll() is not None or time.monotonic() > until:
                raise RuntimeError('FAST-LIO did not register the final scan')
            lio_session.rclpy.spin_once(node, timeout_sec=.05)
        return len(source.sent)

    with profile_as2.ros_node('as2_live_mapping') as node:
        result = lio_session.run_lio(node, feed, folder.name, scans, snapshot)
    _, expected = profile_as2.verify_bag(folder)
    source.complete(expected)
    return result
