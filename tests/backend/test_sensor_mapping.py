"""Offline and simulated onboard data, without a device connection or persistent map writes."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.fixtures.as2_fixture import require_dds

require_dds()
import numpy as np
from mapping.registration.builder import Builder, segments, bag_scans
from mapping.jobs.map_jobs import Maps
from mapping.registration.local_map import encode_cloud, verified_geometry
from mapping.registration.lio_projection import linked_cloud
from data.capture.record import DATA

BAG = "as2-20261201T161000-123456Z"
UP = [0, 0, 9.81]


def room():
    rng = np.random.default_rng(11)
    floor = rng.uniform([-2, -1, -.35], [2, 1, -.35], size=(2300, 3))
    wall = rng.uniform([2, -1, -.35], [2, 1, .8], size=(700, 3))
    return np.vstack([floor, wall])


class MapTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)/"maps"
        self.service = Maps(None, self.folder)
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
        with self.assertRaisesRegex(ValueError, "请选择建图模式"):
            self.service.action(dict(op="start", mode="live", resolution=.1))

    def offline(self, count):
        xyz = room()
        scans = [(i*.2, xyz, UP, count, count+1) for i in range(count)]
        with patch("mapping.jobs.map_jobs.bag_scans", return_value=scans):
            job = self.service.action(dict(op="start", mode="offline", dataset=BAG, resolution=.1))
            self.service.thread.join(5)
        return job["id"]

    def test_static_layer_is_separate_and_verified(self):
        scans = [(i*.2, room(), UP, 4, 4) for i in range(4)]
        points = np.array([[.025, .025, .025]], dtype="<f4")
        api = self.service
        with patch("mapping.jobs.map_jobs.bag_scans", return_value=scans), \
                patch("mapping.jobs.map_jobs.StaticLayer.finish", autospec=True, return_value=points) as finish:
            key = api.action(dict(op="start", mode="offline", dataset=BAG,
                                  resolution=.1, staticLayer=True))["id"]
            api.thread.join(10)
        self.assertEqual(api.status()["phase"], "ready", api.status())
        self.assertEqual(finish.call_args.args[0].count, 4)
        self.assertEqual(api.static_cloud(key), points.tobytes())
        raw = bytes(api.cloud(key))
        self.assertNotEqual(raw, points.tobytes())
        api.action(dict(op="save", id=key, name="静态地图"))
        saved = Maps(None, self.folder)
        self.assertEqual(saved.catalog()[0]["staticPoints"], 1)
        self.assertEqual(saved.static_cloud(key), points.tobytes())
        self.assertEqual(saved.cloud(key), raw)
        package = BytesIO()
        saved.export(key, package)
        with ZipFile(package) as archive:
            self.assertEqual(archive.read("static.xyz"), points.tobytes())
        (saved.directory(key)/"static.xyz").write_bytes(bytes(12))
        with self.assertRaisesRegex(ValueError, "校验"):
            saved.static_cloud(key)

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
        with patch("mapping.jobs.map_jobs.write_map", side_effect=OSError):
            with self.assertRaises(OSError):
                api.action(dict(op="save", id=key, name="room"))
        self.assertEqual(list(self.folder.iterdir()), [])
        api.action(dict(op="save", id=key, name="室内"))
        reopened = Maps(None, self.folder)
        self.assertEqual(reopened.catalog()[0]["name"], "室内")
        self.assertEqual(reopened.cloud(key), cloud)
        for field in ("pixels", "cells", "track", "origin", "resolution"):
            self.assertEqual(reopened.grid(key)[field], grid[field], field)
        folder = reopened.directory(key)
        expected = {"map.pgm", "map.yaml", "grid.json", "map.ply", "info.json", "poses.json"}
        for registered in (False, True):
            with self.subTest(registered=registered):
                if registered:
                    (folder / "registration.json").write_bytes(b'{"frame":"map"}')
                    expected.add("registration.json")
                output = BytesIO()
                reopened.export(key, output)
                with ZipFile(output) as archive:
                    self.assertCountEqual(archive.namelist(), expected)
                    for name in expected:
                        self.assertEqual(archive.read(name), (folder / name).read_bytes())

    def native(self, *, missing=False, bad_stamp=False, alignment=None):
        xyz = room().astype("<f4")
        raw = encode_cloud(dict(zip("xyz", xyz.T)), "pcd")
        digest = hashlib.sha256(raw).hexdigest()
        key, job = "pcd-" + digest, "record-012345abcdef"
        self.folder.mkdir()
        (self.folder / (key + ".pcd")).write_bytes(raw)
        rows = [[i*100000000, i*.01, 0., 0., 0., 0., 0., 1.] for i in range(1, 5)]
        if bad_stamp:
            rows[-1][0] += 10000000
        if not missing:
            doc = dict(job=job, pcd_sha256=digest, odom=len(rows), poses=rows)
            if alignment is not None:
                doc["alignment"] = alignment
            (self.folder / (key + ".poses.json")).write_text(json.dumps(doc))
        scans = [(i*.1, xyz-[i*.01, 0, 0], UP, 5, 5) for i in range(5)]
        stats = dict(gaps=0, lag_ms=0)
        with patch("mapping.jobs.map_jobs.linked_recording", return_value=BAG), \
             patch("mapping.jobs.map_jobs.verify_recording", return_value=dict(imu=stats, cloud=stats)), \
             patch("mapping.jobs.map_jobs.bag_scans", return_value=scans), \
             patch("mapping.registration.builder.icp", side_effect=AssertionError("unexpected ICP")):
            self.service.derive(job, key)
            self.service.thread.join(5)
        return self.service.status()

    def test_auto_save_keeps_onboard_correction(self):
        from mapping.registration.local_map import level_basis
        basis = level_basis(UP / np.linalg.norm(UP))
        with patch("mapping.grid.direction.estimate_rotation") as estimate:
            info = self.native(alignment=dict(rotationDegrees=-12., levelFromCameraInit=basis.tolist()))
        self.assertEqual(info["phase"], "saved", info)
        self.assertEqual(info["onboardRotationDegrees"], -12.)
        estimate.assert_not_called()

    def test_native_cloud_grid_and_track_use_one_pose_source(self):
        info = self.native()
        self.assertEqual(info["phase"], "saved", info)
        self.assertEqual(info["algorithm"], "FAST-LIO2")
        self.assertEqual(linked_cloud(self.folder, info["remote"]), info["pcd"])
        self.assertIsNone(linked_cloud(self.folder, "record-999999999999"))
        self.assertEqual((info["frames"], info["original"]), (4, 5))
        grid = self.service.grid(info["id"])
        folder = self.service.directory(info["id"])
        cloud, poses, registration = verified_geometry(folder, info, grid["version"])
        self.assertEqual(cloud, (folder/"map.pcd").read_bytes())
        frame = np.asarray(json.loads(registration)["map_T_camera_init"])
        xyz = np.frombuffer(self.service.cloud(info["id"]), dtype="<f4").reshape(-1, 3)
        np.testing.assert_allclose(xyz, room() @ frame[:3, :3].T + frame[:3, 3], atol=1e-6)
        expected = np.array([row["map_T_sensor"] for row in json.loads(poses)])[:, :3, 3]
        np.testing.assert_allclose(grid["track3d"], expected)
        np.testing.assert_allclose(grid["track"], expected[:, :2])
        np.testing.assert_allclose(expected[:, 0], [.01, .02, .03, .04], atol=1e-6)
        np.testing.assert_allclose(expected[:, 2], .35, atol=.001)
        self.assertGreater(grid["cells"]["occupied"], 0)
        for field in ("cloudSha256", "registrationSha256", "trajectorySha256", "version", "algorithm"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verified_geometry(folder, {**info, field:""}, grid["version"])

    def test_rotated_grid_preserves_world_frame_track(self):
        key = self.offline(4)
        self.service.action(dict(op="save", id=key, name="room"))
        original = self.service.grid(key)
        path = self.service.directory(key)/"map.yaml"
        path.write_text(path.read_text().replace(", 0.0]", ", 0.5]"))
        grid = self.service.grid(key)
        self.assertEqual(grid["yaw"], .5)
        self.assertEqual(grid["track"], original["track"])
        self.assertEqual(grid["track3d"], original["track3d"])

    def test_native_missing_poses_never_falls_back_to_icp(self):
        info = self.native(missing=True)
        self.assertEqual(info["phase"], "error")
        self.assertIn("轨迹", info["message"])

    def test_native_partial_alignment_cannot_be_saved(self):
        info = self.native(bad_stamp=True)
        self.assertEqual(info["phase"], "error")
        self.assertEqual(info["frames"], 3)
        with self.assertRaises(ValueError):
            self.service.action(dict(op="save", id=info["id"], name="bad"))

    def test_offline_partial_segment_is_labeled(self):
        self.offline(4)
        self.assertIn("4/5", self.service.status()["message"])
        self.assertTrue(self.service.status()["partial"])

    def test_insufficient_scans_do_not_save(self):
        key = self.offline(2)
        self.assertEqual(self.service.status()["phase"], "error")
        with self.assertRaises(ValueError):
            self.service.action(dict(op="save", id=key, name="test"))
        self.assertFalse(self.folder.exists())

    def test_verified_transfer(self):
        import hashlib
        from data.capture import onboard_capture as upstream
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
        prefetched = threading.Event()
        copies = []
        def fake(command, timeout, output=None):
            if "env.sh record" in command:
                output.write((json.dumps({"sealed":db, "size":len(files[db])})+"\n").encode())
                self.assertTrue(prefetched.wait(3), "first part must arrive before recording finishes")
                self.assertFalse(list(self.folder.glob("as2-*")))
                output.write((json.dumps({"path":"recordings/"+key})+"\n").encode())
                return
            if "sha256sum" in command:
                return chr(10).join(hashlib.sha256(v).hexdigest()+"  "+k for k,v in files.items()).encode()
            content = files[command.split()[-1]]
            if "stat -c" in command:
                return str(len(content)).encode()
            copies.append(command.split()[-1])
            output.write(content[:-1] if corrupt else content)
            if copies[-1] == db:
                prefetched.set()
        with patch.object(upstream,"remote",side_effect=fake), patch.object(upstream,"folders",return_value=[self.folder]):
            with self.assertRaises(ValueError):
                upstream.sync_bag("../"+key)
            updates = []
            dataset, quality = upstream.sync_bag(None, seconds=30, progress=lambda **s: updates.append(s))
            self.assertEqual(copies.count(db), 1)
            self.assertEqual(copies.count(second), 1)
            self.assertEqual(updates[0]["received"],len(files[db]))
            self.assertEqual(updates[1]["stage"],"sync")
            self.assertEqual(updates[-1]["checked"], 2)
            self.assertGreater(quality["cloud"]["gaps"],0)
            self.assertEqual((self.folder/dataset/db).read_bytes(),files[db])
            self.assertTrue((self.folder/dataset/"transfer.json").exists())
            self.assertEqual((self.folder/dataset/second).read_bytes(), files[second])
            # A damaged prefetch must be replaced from the final manifest, even on Windows.
            def damaged(seconds, stage, progress):
                (stage / db).write_bytes(b"damaged")
                return key
            with patch.object(upstream, "capture", side_effect=damaged):
                repaired, _ = upstream.sync_bag(None, seconds=30)
            self.assertEqual((self.folder/repaired/db).read_bytes(),files[db])
            missing = files.pop(second)
            with self.assertRaises(ValueError):
                upstream.sync_bag(key)
            files[second] = missing
            corrupt = True
            with self.assertRaises(ValueError):
                upstream.sync_bag(key)
            self.assertEqual(set(self.folder.iterdir()),{self.folder/dataset,self.folder/repaired})

    def test_wired_preview_before_recording_ends(self):
        import base64
        import hashlib
        import json
        from data.capture import onboard_capture as upstream
        received = threading.Event()
        copying = threading.Event()
        updates = []
        def progress(**data):
            if "preview" in data:
                updates.append(data)
                received.set()
        def fake(cmd, timeout, output):
            if "cat " in cmd:
                copying.set()
                self.assertTrue(received.wait(3))
                output.write(b"x")
                return
            output.write(b'{"sealed":"record-123456789abc_0.db3","size":1}\n')
            self.assertTrue(copying.wait(3))
            octree = (b'<PCL-OCT-COMPRESSED>' + bytes(4) + b'\x01\x01\x00' +
                      (12000).to_bytes(8, 'little')).ljust(1451, b'\0')
            for raw in (bytes(12),bytes(36),octree):
                received.clear()
                encoded = base64.b64encode(raw).decode()
                extra = dict(encoding='pcl-octree',points=12000) if raw==octree else {}
                for sha in ('bad',hashlib.sha256(raw).hexdigest()):
                    output.write((json.dumps(dict(preview=encoded,sha=sha,**extra))+'\n').encode())
                self.assertTrue(received.wait(3))
            output.write(b'{"path":"recordings/record-123456789abc"}\n')
        with patch.object(upstream,'remote',side_effect=fake):
            self.folder.mkdir()
            upstream.capture(30,self.folder,progress)
        self.assertEqual(updates[:2],[dict(preview='A'*16),dict(preview='A'*48)])
        self.assertEqual(len(updates),3)
        self.assertTrue(updates[2]['preview'].startswith('pcl:'))

    def test_unsplit_recorder_and_failed_prefetch(self):
        from data.capture import onboard_capture as upstream
        key = "record-123456789abc"
        self.folder.mkdir()
        def fake(cmd, timeout, output):
            if "cat " in cmd:
                output.write(b"partial")
                raise ValueError("interrupted")
            output.write(events)
        with patch.object(upstream, "remote", side_effect=fake):
            end = b'{"path":"recordings/record-123456789abc"}\n'
            for events in (end, b'{"sealed":"record-123456789abc_0.db3","size":50}\n'+end):
                self.assertEqual(upstream.capture(30, self.folder, lambda **kw: None), key)
                self.assertEqual(list(self.folder.iterdir()), [])

    def test_sync_retry_does_not_record_twice(self):
        from data.capture.console import Center
        api = Maps(Center({}), self.folder)
        scans = [(i*.2,room(),UP,4,4) for i in range(4)]
        with patch("data.capture.onboard_capture.capture",return_value="record-123456789abc") as record, \
             patch("data.capture.onboard_capture.manifest",side_effect=ValueError("断开")), \
             patch("mapping.jobs.map_jobs.bag_scans",return_value=scans):
            options = dict(op="start",mode="onboard",seconds=30,resolution=.05)
            task = api.action(options)
            api.thread.join(4)
            self.assertEqual(api.status()["phase"], "error")
            self.assertFalse(api.center.onboard)
            with patch("data.capture.onboard_capture.sync_bag",return_value=(BAG,{})) as sync:
                api.action(dict(options,retry=True,id=task["id"]))
                api.thread.join(4)
                self.assertEqual(sync.call_args.args[0], "record-123456789abc")
            record.assert_called_once()
            self.assertEqual(record.call_args.args[0],30)
        self.assertEqual(api.status()["phase"],"ready")

    def test_record_only_finishes_after_sync_without_consuming_the_bag(self):
        from data.capture.console import Center
        api = self.service
        api.center = Center({})
        with patch("data.capture.onboard_capture.sync_bag", return_value=(BAG, {})), \
             patch("mapping.jobs.map_jobs.bag_scans") as scans:
            api.action(dict(op="start", mode="onboard", seconds=15, build=False, resolution=.1))
            api.thread.join(4)
        self.assertEqual(api.status()["phase"], "recorded")
        self.assertEqual(api.status()["dataset"], BAG)
        self.assertFalse(api.center.onboard)
        scans.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_timed_onboard_capture(self):
        from data.capture.console import Center
        api = Maps(Center({}), self.folder)
        with self.assertRaises(ValueError):
            api.action(dict(op="start",mode="onboard",seconds=0,resolution=.05))
        scans = [(i*.2,room(),UP,4,4) for i in range(4)]
        with patch("data.capture.onboard_capture.sync_bag",return_value=(BAG,{})), \
             patch("mapping.jobs.map_jobs.bag_scans",return_value=scans):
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
