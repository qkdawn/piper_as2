"""Offline and simulated live data, without a device connection or persistent map writes."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.as2_fixture import require_dds

ROOT = require_dds()
sys.path.insert(0, str(ROOT/"web"))
import numpy as np
from sensors.mapping import Builder, segments, bag_scans
from sensors.map_jobs import Maps, FILES, CLOUD, LASER_IMU, live_scan
from sensors.record import DATA

BAG = "as2-20261201T161000-123456Z"
UP = [0, 0, 9.81]


def room():
    rng = np.random.default_rng(11)
    floor = rng.uniform([-2, -1, -.35], [2, 1, -.35], size=(2300, 3))
    wall = rng.uniform([2, -1, -.35], [2, 1, .8], size=(700, 3))
    return np.vstack([floor, wall])


class Feed:
    def begin_mapping(self, source):
        from types import SimpleNamespace
        self.recorder = SimpleNamespace(detail={"recording": True})
        return dict(dataset=BAG, recording=True)

    def end_mapping(self):
        self.recorder.detail["recording"] = False
        return dict(written=self.n, dropped=0)

    def __init__(self):
        self.thread = object()
        self.state_lock = threading.Lock()
        self.n = 0
        self.xyz = room()

    @property
    def state(self):
        self.n += 1
        return dict(source="bridge", rows=[
            dict(topic=CLOUD, selected=True, fresh=True, stamp_last=self.n*.2),
            dict(topic=LASER_IMU, selected=True, fresh=True,
                 sample=dict(linear_acceleration=dict(zip("xyz", UP)))),
        ])

    @property
    def cloud(self):
        return (CLOUD, self.n, time.perf_counter(), self.xyz)


class MapTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)/"maps"
        self.service = Maps(Feed(), self.folder)
        self.addCleanup(self.service.close)

    def test_votes_and_alignment(self):
        points = room()
        b = Builder(.05)
        for i in range(2):
            b.add(i*.2, points, UP)
            self.assertEqual(set(b.grid()["pixels"]), {127})
        b.add(.4, points-[.015, 0, 0], UP)
        self.assertAlmostEqual(b.pose[0, 3], .015, delta=.006)
        self.assertEqual(set(b.grid()["pixels"]), {0, 127, 254})
        for stamp in (.4, .1, 2, float("nan")):
            with self.assertRaises(ValueError):
                b.add(stamp, points, UP)
        self.assertEqual(len(b.poses), 3)

    def test_moving_room_does_not_drift_sideways(self):
        points = room()
        b = Builder(.05)
        for i in range(15):
            b.add(i*.2, points-[i*.015, 0, 0], UP)
        np.testing.assert_allclose(b.pose[:3, 3], [.21, 0, .35], atol=.002)

    def test_reject_invalid_data(self):
        self.assertEqual(segments(list(enumerate([0, .2, 1.7, 1.9, 2.1, 1.2]))),
                         [(2, 1.7), (3, 1.9), (4, 2.1)])
        with self.assertRaises(ValueError):
            Builder(.03)
        with self.assertRaises(ValueError):
            Builder(.1).add(0, room()+[0, 0, 1], UP)
        with self.assertRaises(ValueError):
            list(bag_scans("../"+BAG))
        with self.assertRaises(ValueError):
            self.service.export("../maps", BytesIO())
        with patch("sensors.map_jobs.time.perf_counter", side_effect=[1, 5]):
            self.assertIsNone(live_scan(self.service.center))

    def offline(self, count):
        xyz = room()
        scans = [(i*.2, xyz, UP, count, count+1) for i in range(count)]
        with patch("sensors.map_jobs.bag_scans", return_value=scans):
            job = self.service.action(dict(op="start", mode="offline", dataset=BAG, resolution=.1))
            self.service.thread.join(5)
        return job["id"]

    def test_save_only_on_request_and_round_trip(self):
        key = self.offline(4)
        api = self.service
        self.assertEqual(api.status()["phase"], "ready")
        self.assertFalse(self.folder.exists())
        grid, cloud = api.grid(key), api.cloud(key)
        self.assertEqual(len(cloud), api.status()["points"]*12)
        for bad in [dict(op="start", mode="live", resolution=.1),
                    dict(op="discard", id="other"), dict(op="save", id=key, name=" ")]:
            with self.assertRaises(ValueError):
                api.action(bad)
        with patch("sensors.map_jobs.write_map", side_effect=OSError):
            with self.assertRaises(OSError):
                api.action(dict(op="save", id=key, name="room"))
        self.assertEqual(list(self.folder.iterdir()), [])
        api.action(dict(op="save", id=key, name="室内"))
        reopened = Maps(None, self.folder)
        self.assertEqual(reopened.catalog()[0]["name"], "室内")
        self.assertEqual(reopened.cloud(key), cloud)
        for field in ("pixels", "cells", "track", "origin", "resolution"):
            self.assertEqual(reopened.grid(key)[field], grid[field], field)
        output = BytesIO()
        reopened.export(key, output)
        with ZipFile(output) as archive:
            self.assertEqual(set(archive.namelist()), set(FILES))
            self.assertIsNone(archive.testzip())

    def test_insufficient_scans_do_not_save(self):
        key = self.offline(2)
        self.assertEqual(self.service.status()["phase"], "error")
        with self.assertRaises(ValueError):
            self.service.action(dict(op="save", id=key, name="test"))
        self.assertFalse(self.folder.exists())

    def test_verified_transfer(self):
        import hashlib
        from sensors import onboard_capture as upstream
        key = "record-0123456789ab"
        origin = next(iter(DATA.glob("as2-*/*.db3")), None)
        if not origin:
            self.skipTest("requires a local example")
        db = key+"_0.db3"
        files = {db:origin.read_bytes(), "metadata.yaml":(origin.parent/"metadata.yaml").read_bytes().replace(
            origin.name.encode(), db.encode())}
        import json
        from ruamel.yaml import YAML
        meta = YAML(typ="safe").load(files["metadata.yaml"])
        second = key+"_1.db3"
        meta["rosbag2_bagfile_information"]["relative_file_paths"] = [db, second]
        files["metadata.yaml"] = json.dumps(meta).encode()
        files[second] = files[db]
        corrupt = False
        def fake(command, timeout, output=None):
            if "sha256sum" in command:
                return chr(10).join(hashlib.sha256(v).hexdigest()+"  "+k for k,v in files.items()).encode()
            content = files[command.split()[-1]]
            if "stat -c" in command:
                return str(len(content)).encode()
            output.write(content[:-1] if corrupt else content)
        with patch.object(upstream,"remote",side_effect=fake), patch.object(upstream,"folders",return_value=[self.folder]):
            with self.assertRaises(ValueError):
                upstream.sync_bag("../"+key)
            dataset, quality = upstream.sync_bag(key)
            self.assertGreater(quality["cloud"]["gaps"],0)
            self.assertEqual((self.folder/dataset/db).read_bytes(),files[db])
            self.assertTrue((self.folder/dataset/"transfer.json").exists())
            self.assertEqual((self.folder/dataset/second).read_bytes(), files[second])
            missing = files.pop(second)
            with self.assertRaises(ValueError):
                upstream.sync_bag(key)
            files[second] = missing
            corrupt = True
            with self.assertRaises(ValueError):
                upstream.sync_bag(key)
            self.assertEqual(len(list(self.folder.iterdir())),1)

    def test_sync_retry_does_not_record_twice(self):
        from sensors.console import Center
        api = Maps(Center({}), self.folder)
        scans = [(i*.2,room(),UP,4,4) for i in range(4)]
        with patch("sensors.onboard_capture.capture",return_value="record-123456789abc") as record, \
             patch("sensors.onboard_capture.sync_bag",side_effect=[ValueError("断开"),(BAG,{})]), \
             patch("sensors.map_jobs.bag_scans",return_value=scans):
            options = dict(op="start",mode="onboard",seconds=30,resolution=.05)
            task = api.action(options)
            api.thread.join(4)
            self.assertEqual(api.status()["phase"], "error")
            self.assertFalse(api.center.onboard)
            api.action(dict(options,retry=True,id=task["id"]))
            api.thread.join(4)
            record.assert_called_once_with(30)
        self.assertEqual(api.status()["phase"],"ready")

    def test_timed_onboard_capture(self):
        from sensors.console import Center
        api = Maps(Center({}), self.folder)
        with self.assertRaises(ValueError):
            api.action(dict(op="start",mode="onboard",seconds=0,resolution=.05))
        scans = [(i*.2,room(),UP,4,4) for i in range(4)]
        with patch("sensors.onboard_capture.capture",return_value="record-123456789abc"), \
             patch("sensors.onboard_capture.sync_bag",return_value=(BAG,{})), \
             patch("sensors.map_jobs.bag_scans",return_value=scans):
            api.action(dict(op="start",mode="onboard",seconds=30,resolution=.05))
            api.thread.join(4)
        self.assertEqual(api.status()["phase"],"ready")
        self.assertEqual(api.status()["dataset"],BAG)

    def test_new_revision_keeps_previous_map(self):
        original = self.offline(4)
        api = self.service
        api.action(dict(op="save", id=original, name="一楼"))
        before = api.cloud(original)
        key = self.offline(4)
        with self.assertRaises(ValueError):
            api.action(dict(op="save", id=key, name="一楼", parent="unknown"))
        saved = api.action(dict(op="save", id=key, name="一楼", parent=original))
        self.assertEqual((saved["scene"],saved["revision"]), (original, 2))
        self.assertEqual(api.cloud(original), before)

    def test_mapping_borrows_manual_recording(self):
        from sensors.console import Center
        c = Center({})
        c.state["source"] = "wifi"
        c.selected = {LASER_IMU, CLOUD}
        with patch("sensors.record.DATA", self.folder):
            c.recorder.start([LASER_IMU])
            try:
                with self.assertRaises(ValueError):
                    c.begin_mapping(None)
                with self.assertRaises(ValueError):
                    c.recorder.start([CLOUD])
                self.assertEqual(c.recorder.topics, {LASER_IMU})
            finally:
                c.recorder.stop()
            c.recorder.start([LASER_IMU, CLOUD])
            try:
                self.assertFalse(c.begin_mapping(None)["recording"])
                for operation in (c.finish, c.stop, lambda: c.select(CLOUD, False)):
                    with self.assertRaises(ValueError):
                        operation()
                c.end_mapping()
                self.assertTrue(c.recorder.detail["recording"])
            finally:
                c.recorder.stop()

    def test_auto_record_and_restore(self):
        from sensors.console import Center
        c = Center({})
        c.state["source"] = "wired"
        c.selected = {LASER_IMU}
        with patch("sensors.record.DATA", self.folder):
            task = c.begin_mapping(None)
            self.assertEqual(c.selected, {LASER_IMU, CLOUD})
            c.recorder.push(CLOUD, b"sample", 1)
            c.recorder.push(LASER_IMU, b"sample", 2)
            result = c.end_mapping()
            self.assertEqual((result["clouds"],result["imu"]), (1,1))
            self.assertTrue((self.folder/task["dataset"]/"metadata.yaml").is_file())
            self.assertEqual(c.selected, {LASER_IMU})
            self.assertFalse(c.recorder.detail["recording"])
            with patch.object(c.recorder,"start", side_effect=ValueError("disk")):
                with self.assertRaises(ValueError):
                    c.begin_mapping(None)
                self.assertEqual(c.selected,{LASER_IMU})
                self.assertIsNone(c.mapping)

    def test_live_stop_and_discard(self):
        api = self.service
        key = api.action(dict(op="start", mode="live", resolution=.05))["id"]
        end = time.monotonic()+5
        while api.status()["frames"] < 3 and time.monotonic() < end:
            time.sleep(.025)
        api.action(dict(op="stop", id=key))
        api.thread.join(3)
        status = api.status()
        self.assertEqual(status["dataset"], BAG)
        self.assertFalse(api.center.recorder.detail["recording"])
        self.assertEqual(status["phase"], "ready")
        self.assertEqual(len(api.grid(key)["track"]), status["frames"])
        self.assertEqual(api.action(dict(op="discard", id=key)), {"phase":"idle"})
        self.assertFalse(self.folder.exists())

    def test_local_recording_if_available(self):
        candidates = sorted(DATA.glob("as2-*/metadata.yaml"), reverse=True)
        for path in candidates:
            try:
                scans = bag_scans(path.parent.name)
                first = next(scans)
            except ValueError:
                continue
            try:
                self.assertGreaterEqual(first[3], 3)
                self.assertGreaterEqual(first[4], first[3])
                self.assertGreater(len(first[1]), 0)
                self.assertGreater(next(scans)[0], first[0])
            finally:
                scans.close()
            return
        self.skipTest("No completed local LiDAR bag")
