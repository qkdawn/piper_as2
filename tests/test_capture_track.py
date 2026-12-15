"""Exercise the isolated FAST-LIO preview protocol without ROS, SSH or hardware."""
import base64
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row
import unittest
from unittest.mock import Mock, patch

import numpy as np

from tests.test_onboard import ROOT, load, load_slam


JOB = "record-123456789abc"
PC = (b"<PCL-OCT-COMPRESSED>" + bytes(4) + b"\x01\x01\x00" + (1).to_bytes(8, "little")).ljust(1140, b"\0")


def header(t):
    return Row(frame_id="camera_init", stamp=Row(sec=t, nanosec=0))


def odometry(t):
    return Row(header=header(t), child_frame_id="body", pose=Row(pose=Row(position=Row(x=t, y=.5, z=-2))))


def cloud(t):
    return Row(header=header(t), width=1, height=1, row_step=12, point_step=12, is_bigendian=False,
               fields=[Row(name=k, datatype=7, count=1, offset=i*4) for i, k in enumerate("xyz")],
               data=np.asarray([1, .5, -2], dtype="<f4").tobytes())


class PreviewTrack(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.board = load_slam()
        self.board.LATEST = self.root / "latest.json"
        self.profile = self.board.profile_as2
        with patch.dict(sys.modules, profile_as2=self.profile):
            module = load("onboard/preview.py")
        self.enterContext(patch.object(module, "compress", return_value=PC))
        self.enterContext(patch.object(self.profile, "Path", return_value=self.root))
        self.snap = module.Snapshot(self.root / (JOB+".oct"))
        with patch.object(sys, "path", [str(ROOT / "web"), *sys.path]):
            import as2_slam
            self.web = as2_slam

    def test_pose_and_cloud_match_by_time_and_frame_in_both_orders(self):
        self.snap.odometry(odometry(4))
        self.snap.receive(cloud(5))
        self.snap.odometry(odometry(5))
        sha, raw = self.profile.snapshot(JOB)
        self.assertEqual(raw, PC)
        meta = self.profile.preview_meta(JOB, sha, raw)
        self.assertEqual(self.web.preview_payload(meta, raw)["track"], [(4, .5, -2), (5, .5, -2)])
        self.assertNotIn("track", self.profile.preview_meta(JOB, "0"*64, raw))
        invalid = odometry(6)
        invalid.header.frame_id = "another_frame"
        self.snap.odometry(invalid)
        self.snap.odometry(odometry(7))
        self.snap.next = 0
        self.snap.receive(cloud(6))
        self.assertNotIn("track", self.profile.preview_meta(JOB, sha, raw))
        for broken in [None, "!", "A"*2049, base64.b64encode(struct.pack("<fff", float("nan"), 1, 2)).decode()]:
            self.assertEqual(self.web.preview_payload(dict(meta, track=broken), raw)["track"], [])

    def test_bounded_track_arrives_on_both_transports(self):
        for t in range(150):
            self.snap.odometry(odometry(t))
        self.snap.receive(cloud(149))
        with patch.object(self.web, "Thread"):
            session = self.web.SlamSession(Mock(is_connected=True), lambda: True)
        self.addCleanup(session.close)
        adapter = self.board.Adapter(lambda text: session.receive(dict(data=text)))
        adapter.job = JOB
        adapter.state = lambda: dict(job=JOB, phase="recording")
        adapter.report()
        session.conn.publish.side_effect = lambda topic, cmd: (adapter.command(cmd), adapter.tick())
        session.preview(session.last[1])
        wireless = session.action("status")
        self.assertEqual(len(wireless["track"]), 128)
        self.assertEqual(wireless["track"][-1], (149, .5, -2))
        with patch.object(sys, "path", [str(ROOT / "web"), *sys.path]):
            from sensors import onboard_capture

        events = []
        def record(cmd, timeout, stream):
            meta = self.profile.preview_meta(JOB, *self.profile.snapshot(JOB))
            stream.write((json.dumps(dict(meta, preview=base64.b64encode(PC).decode()))+"\n").encode())
            stream.write(json.dumps(dict(path="recordings/"+JOB)).encode())

        with patch.object(onboard_capture, "remote", record):
            onboard_capture.capture(30, self.root, lambda **event: events.append(event))
        self.assertEqual(events, [dict(track=wireless["track"], preview=wireless["preview"])])
        # No additional voxels entered the registered map during this step.
        self.snap.next = 0
        self.snap.odometry(odometry(150))
        self.snap.receive(cloud(150))
        adapter.report()
        session.preview(session.last[1])
        self.assertEqual(session.action("status")["track"][-1], (150, .5, -2))
        self.assertEqual(session.conn.publish.call_count, 1)
