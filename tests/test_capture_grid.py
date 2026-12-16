"""Isolated capture results. No AS2, SSH, or writes to user maps."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from tests.as2_fixture import require_dds

ROOT = require_dds()
sys.path.insert(0, str(ROOT / "web"))
from as2_slam import CaptureGrid
from sensors.assets import catalog, export_files
from sensors.map_jobs import Maps, plan_reason
from tests.test_sensor_mapping import BAG, room, UP


JOB = "record-0123456789ab"
PCD = b"original FAST-LIO bytes"
KEY = "pcd-" + sha256(PCD).hexdigest()
QUALITY = {stream: dict(gaps=0, lag_ms=0) for stream in ("imu", "cloud")}


def scans(gravity=UP, total=4):
    return [(i*.2, room(), gravity, 4, total) for i in range(4)]


class CaptureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.bag = root / "recordings" / BAG
        self.bag.mkdir(parents=True)
        self.maps = Maps(Mock(), root / "maps")
        self.maps.folder.mkdir()
        self.addCleanup(self.maps.close)
        self.cloud = self.maps.folder / (KEY + ".pcd")
        self.cloud.write_bytes(PCD)
        self.patch("resource_store.HOME", root)
        self.patch("resource_store.BASE", root)
        self.remote = self.patch("sensors.onboard_capture.remote", side_effect=AssertionError("unexpected SSH"))

    def patch(self, *args, **kwargs):
        mock = patch(*args, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def record(self, job=JOB):
        files = {"metadata.yaml": b"storage_identifier: sqlite3\n", job+"_0.db3": b"recording bytes"}
        for name, content in files.items():
            (self.bag / name).write_bytes(content)
        digest = {name: sha256(content).hexdigest() for name, content in files.items()}
        (self.bag / "transfer.json").write_text(json.dumps(dict(remote=job, sha256=digest)))

    def done(self):
        self.maps.thread.join(5)
        self.assertFalse(self.maps.thread.is_alive())
        self.remote.assert_not_called()
        self.assertEqual(self.cloud.read_bytes(), PCD)
        return self.maps.status()

    def test_named_cloud_is_still_the_original_readonly_capture(self):
        data = dict(op="save_capture", id=KEY, source=KEY, name="  工作区  ")
        for bad in (dict(id="walk"), dict(source="other"), dict(name="  "), dict(name="x" * 51)):
            with self.assertRaises(ValueError):
                self.maps.action(dict(data, **bad))
        self.assertEqual(self.maps.action(data), dict(id=KEY, name="工作区", named=True))
        self.maps.action(data)
        with self.assertRaisesRegex(ValueError, "已保存"):
            self.maps.action(dict(data, name="冲突"))
        path, item = catalog(self.maps)[KEY]
        self.assertTrue(item["readonly"])
        self.assertEqual((path, item["name"], path.read_bytes()), (self.cloud, "工作区", PCD))
        buf = BytesIO()
        with ZipFile(buf, "w") as archive:
            export_files(archive, path, item, "capture/", "raw", lambda n: None)
        with ZipFile(buf) as archive:
            self.assertEqual(archive.read("capture/" + self.cloud.name), PCD)
        saved = next(m for m in Maps(None, self.maps.folder).catalog() if m["id"] == KEY)
        self.assertTrue(saved["named"])
        self.assertEqual(saved["name"], item["name"])
        self.assertEqual(list(self.maps.folder.iterdir()), [self.cloud])
        self.remote.assert_not_called()

    def test_wireless_uses_only_this_capture_and_is_idempotent(self):
        self.record("record-ffffffffffff")
        with self.assertRaisesRegex(ValueError, "同次"):
            self.maps.derive(JOB, KEY)
        self.assertEqual(self.maps.status()["phase"], "idle")
        self.assertFalse(self.maps.catalog()[0]["plannable"])
        self.patch("sensors.onboard_capture.timing", return_value=QUALITY)
        source = self.patch("sensors.map_jobs.bag_scans", return_value=scans())
        self.maps.derive("record-ffffffffffff", KEY)
        saved = self.done()
        self.assertEqual(saved["phase"], "saved")
        self.assertEqual(saved["pcd"], KEY)
        self.assertEqual(saved["source"], BAG)
        before = self.maps.grid(saved["id"])
        self.assertTrue(before["track"])
        self.assertTrue(self.maps.cloud(saved["id"]))
        name = dict(op="save_capture", id=saved["id"], source=KEY, name="南区")
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.maps.action(dict(name, source="pcd-" + "a"*64))
        folder = self.maps.directory(saved["id"])
        originals = {f.name: f.read_bytes() for f in folder.iterdir()}
        self.maps.action(name)
        self.assertEqual(self.maps.status()["name"], "南区")
        buf = BytesIO()
        self.maps.export(saved["id"], buf)
        with ZipFile(buf) as archive:
            self.assertEqual({n: archive.read(n) for n in archive.namelist()}, originals)
        named = {m["id"]: m for m in self.maps.catalog()}
        self.assertEqual(named[saved["id"]]["name"], "南区")
        self.assertFalse(named[KEY]["named"])
        self.assertEqual(before, self.maps.grid(saved["id"]))
        self.assertEqual(self.cloud.read_bytes(), PCD)
        reopened = Maps(None, self.maps.folder)
        again = reopened.derive("record-ffffffffffff", KEY)
        self.assertEqual(again["id"], saved["id"])
        source.assert_called_once_with(BAG)

    def test_changed_recording_never_reaches_fusion(self):
        self.record()
        (self.bag / (JOB+"_0.db3")).write_bytes(b"corrupt")
        source = self.patch("sensors.map_jobs.bag_scans")
        self.maps.derive(JOB, KEY)
        result = self.done()
        self.assertEqual(result["phase"], "error")
        self.assertIn("清单不符", result["message"])
        source.assert_not_called()

    def test_onboard_auto_saves_as_a_new_map_and_keeps_manual_fallback(self):
        self.patch("sensors.onboard_capture.sync_bag", return_value=(BAG, QUALITY))
        options = dict(op="start", mode="onboard", seconds=15, resolution=.1, auto=True, name="Test")
        with patch("sensors.map_jobs.bag_scans", return_value=scans()):
            self.maps.action(options)
            first = self.done()
        self.assertEqual(first["phase"], "saved")
        before = self.maps.cloud(first["id"])
        for source in (scans(None), scans(total=5)):
            with patch("sensors.map_jobs.bag_scans", return_value=source):
                self.maps.action(options)
                draft = self.done()
            self.assertEqual(draft["phase"], "ready")
            self.assertTrue(draft["planIssue"])
            self.maps.action(dict(op="discard", id=draft["id"]))
        self.assertEqual(before, self.maps.cloud(first["id"]))

    def test_stale_wireless_reply_does_not_trigger_local_job(self):
        hook = CaptureGrid(9999)
        post = self.patch("local_http.loopback", return_value=(200, {}, b'{"id":"grid","dataset":"bag"}'))
        hook.observe(dict(phase="ready", job=JOB))
        hook.submit(JOB, KEY)
        hook.observe(dict(phase="recording", job=JOB))
        hook.submit("record-ffffffffffff", KEY)
        post.assert_not_called()
        hook.submit(JOB, KEY)
        hook.submit(JOB, KEY)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[1], "/maps/derive")
        self.assertEqual(json.loads(post.call_args.args[2]), {"pcd": KEY, "job": JOB})

    def test_navigation_limits(self):
        grid = dict(width=100, height=1000, cells={"free":1000}, resolution=.1)
        self.assertEqual(plan_reason(grid), "")
        for changes in (dict(mode="raw"), dict(yaw=.1), dict(resolution=.2),
                        dict(height=1001), dict(cells={"free":0})):
            self.assertTrue(plan_reason({**grid, **changes}))
