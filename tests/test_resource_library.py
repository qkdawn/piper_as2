"""Offline library tests. All imports, recordings and deletions use temporary roots."""

import io
import json
import sqlite3
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from tests.as2_fixture import require_dds

ROOT = require_dds()
sys.path.insert(0, str(ROOT / "web"))
import resource_store as store
from rosbags.rosbag2 import Reader
from sensors import activities
from sensors.assets import Library
from sensors.map_jobs import Maps
from sensors.record import Recorder
from sensors.replay import recording, cloud_frame, CLOUD, LASER_IMU
from sensors.bags import open_recording


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = self.base / "store"
        paths = patch.multiple(store, BASE=self.base, HOME=self.home)
        paths.start()
        self.addCleanup(paths.stop)
        self.lib = Library(Maps(None))
        self.addCleanup(self.lib.close)

    def job(self, ok=True, **args):
        j = self.lib.action(args)
        self.lib.pool.submit(lambda: None).result(timeout=25)
        self.assertEqual(j["phase"], "已完成" if ok else "失败", j)
        self.assertLessEqual(j["created_at"], j["started_at"])
        self.assertLessEqual(j["started_at"], j["finished_at"])
        self.assertFalse((self.home / "exports" / (j["id"] + ".part")).exists())
        return j["id"]

    def upload(self, files):
        key = uuid4().hex
        for name, raw in files.items():
            self.lib.upload(key, name, len(raw), io.BytesIO(raw))
        return key

    def row(self, key):
        return next(r for r in self.lib.listing()["items"] if r["id"] == key)

    def test_legacy_frames_are_classified_only_from_consistent_evidence(self):
        for middle, expected in [("arena", "arena"), (None, None), ("different", None)]:
            key = "sim-" + uuid4().hex
            frame = dict(truth=[0, 0, 0], pose=[0, 0, 0], scan=[2.] * 180, scene="arena")
            data = [dict(frame, elapsed=0), dict(frame, elapsed=1, scene=middle), dict(frame, elapsed=2)]
            store.write_frames(dict(id=key, mode="manual", frames=data, start=True, finish=True))
            path = store.find("simulations", key) / "frames.db"
            with sqlite3.connect(path) as db:
                info = json.loads(db.execute("SELECT doc FROM info").fetchone()[0])
                for field in ("sceneId", "sceneVersion", "hasLidar", "mappingReason", "run"):
                    info.pop(field, None)
                db.execute("UPDATE info SET doc=?", (store.dump(info),))
            db.close()
            before = path.read_bytes()
            item = self.row(key)
            self.assertEqual(item["sceneId"], expected)
            self.assertEqual(item["scene"], "室内实验场" if expected else "")
            self.assertEqual(item["sceneLocked"], bool(expected))
            self.assertTrue(item["hasLidar"])
            self.assertEqual(bool(item.get("mappingReason")), not bool(expected))
            self.assertEqual(path.read_bytes(), before)

    def test_manual_assignment_protects_native_fields_and_readonly_files(self):
        from hashlib import sha256

        bridge = self.base / "maps"
        bridge.mkdir()
        cloud = b"archived PCD"
        key = "pcd-" + sha256(cloud).hexdigest()
        path = bridge / (key + ".pcd")
        path.write_bytes(cloud)
        registration = dict(op="classify", ids=[key], sceneId="site-3", scene="三楼", origin="sim")
        with patch.object(self.lib.maps, "folder", bridge):
            self.lib.action(registration)
            row = self.row(key)
            self.assertTrue(row["readonly"] and row["originLocked"])
            self.assertFalse(row["sceneLocked"])
            self.assertEqual((row["sceneId"], row["scene"], row["origin"]), ("site-3", "三楼", "real"))
            with self.assertRaises(ValueError):
                self.lib.action(dict(op="classify", ids=[key], origin="sim"))
            with self.assertRaises(ValueError):
                self.lib.action(dict(registration, sceneId="../../bad"))
            self.lib.action(dict(registration, sceneId="", scene=""))
            self.assertFalse(self.row(key)["sceneId"])
            self.assertEqual(path.read_bytes(), cloud)

    def test_interrupted_upload_can_retry_without_overwriting(self):
        key = uuid4().hex
        name = "metadata.yaml"
        with self.assertRaises(ValueError):
            self.lib.upload(key, name, 4, io.BytesIO(b"ab"))
        self.lib.upload(key, name, 4, io.BytesIO(b"good"))
        with self.assertRaises(FileExistsError):
            self.lib.upload(key, name, 3, io.BytesIO(b"bad"))
        self.assertEqual((self.lib.staging(key) / name).read_bytes(), b"good")
        self.assertFalse(self.lib.uploads)

    def test_bad_batch_keeps_prior_frames_and_mode(self):
        key = "sim-" + uuid4().hex
        frame = dict(elapsed=1, truth=[0, 0, 0])
        store.write_frames(dict(id=key, mode="manual", start=True, frames=[frame]))
        before = store.read_frames(key, 0)
        with self.assertRaises(ValueError):
            store.write_frames(dict(id=key, mode="auto", frames=[dict(frame, elapsed=2), frame]))
        self.assertEqual(store.read_frames(key, 0), before)

    def test_compare_world_truth_and_localized_poses_are_distinct(self):
        key = "sim-" + uuid4().hex
        f = dict(truth=[8, 2, 0], elapsed=5, pose=[1, 2, 0], mapId="a"*64, mapFrame="map", speed=1.5)
        store.write_frames(dict(id=key, mode="auto", start=True, frames=[f, dict(f, elapsed=5.25)]))
        run = self.lib.listing(key)
        self.assertEqual((run["frameId"], run["mapId"]), ("map", f["mapId"]))
        self.assertEqual([s["ms"] for s in run["samples"]], [0, 250])
        self.assertEqual(run["samples"][0]["pose"], f["pose"])
        # A single loss of localization between display samples invalidates the overlay.
        lost = dict(f, elapsed=6, mapFrame=None)
        store.write_frames(dict(id=key, mode="auto", finish=True, frames=[lost, dict(f, elapsed=7)]))
        with patch("sensors.comparison.LIMIT", 1):
            run = self.lib.listing(key)
        self.assertIsNone(run["mapId"])
        self.assertEqual(run["samples"][-1]["pose"], f["truth"])
        self.lib.action(dict(op="trash", ids=[key]))
        with self.assertRaises(ValueError):
            self.lib.listing(key)

    def test_physics_multiplier_is_not_linear_velocity(self):
        key = "sim-" + uuid4().hex
        f = dict(truth=[0, 0, 0], elapsed=2, speed=.2, position_m=[0, 0, .35])
        store.write_frames(dict(id=key, mode="mujoco", start=True, finish=True, frames=[f]))
        sample = self.lib.listing(key)["samples"][0]
        self.assertIsNone(sample["speed"])
        self.assertEqual(sample["height"], .35)

    def test_pose_bag_records_capture_source_but_frame_name_does_not_prove_map(self):
        from sensors.schema import ROS
        from sensors.assets import bag_details
        from ruamel.yaml import YAML

        t = ROS.types
        stamp = t["builtin_interfaces/msg/Time"](1, 0)
        header = t["std_msgs/msg/Header"](stamp, "map")
        pose = t["geometry_msgs/msg/Pose"](t["geometry_msgs/msg/Point"](3., 4., 0.),
                                             t["geometry_msgs/msg/Quaternion"](0., 0., 0., 1.))
        kind = "geometry_msgs/msg/PoseStamped"
        raw = ROS.serialize_cdr(t[kind](header, pose), kind)
        topic = "rt/utlidar/robot_pose"
        writer = Recorder()
        writer.start([topic], source="wired")
        try:
            for dt in (0, 100000000):
                writer.push(topic, raw, 1700000000000000000+dt)
        finally:
            writer.stop()
        key = writer.detail["dataset"]
        folder = store.find("recordings", key)
        self.assertEqual(bag_details(folder)["origin"], "real")
        self.assertFalse(bag_details(folder)["hasLidar"])
        self.assertEqual(self.row(key)["topicsList"], [dict(name=topic[2:], type=kind, count=2)])
        run = self.lib.listing(key)
        self.assertEqual([s["ms"] for s in run["samples"]], [0, 100])
        self.assertEqual(run["samples"][0]["pose"], [3., 4., 0.])
        self.assertEqual(run["frameId"], "map")
        self.assertIsNone(run["mapId"])
        path = folder/"metadata.yaml"
        yaml = YAML(typ="safe")
        meta = yaml.load(path.read_bytes())
        meta["rosbag2_bagfile_information"]["custom_data"] = dict(
            as2_map_sha256="a"*64, as2_map_frame="map")
        yaml.dump(meta, path)
        self.assertEqual(bag_details(folder)["origin"], "unknown")
        self.assertEqual(self.lib.listing(key)["mapId"], "a"*64)
        self.lib.action(dict(op="classify", ids=[key], sceneId="mine-A", scene="甲矿", origin="real"))
        row = self.row(key)
        self.assertEqual((row["origin"], row["originNote"], row["scene"]), ("real", "手动标注", "甲矿"))
        self.assertEqual(bag_details(folder)["origin"], "unknown")
        self.lib.action(dict(op="classify", ids=[key], origin="unknown"))
        self.assertEqual(self.row(key)["origin"], "unknown")

    def test_offline_mapping_uses_recorded_beams_and_pose_without_truth_or_map(self):
        key = "sim-" + uuid4().hex
        frames = [dict(elapsed=i * .1, truth=[99, 99, 0], pose=[25, -1, 0],
                       scene="minexplore", sceneVersion="b"*64, run="test-1",
                       scan=[1.5] * 90 + [15.] + [1.5] * 89) for i in range(4)]
        store.write_frames(dict(id=key, mode="manual", start=True, frames=frames))
        self.assertFalse(any(r["name"] == key for r in self.lib.recordings(simulation=True)))
        store.write_frames(dict(id=key, mode="manual", finish=True))
        self.assertEqual(self.lib.recordings(simulation=True)[0]["name"], key)
        self.assertFalse(any(r["name"] == key for r in self.lib.recordings()))
        maps = self.lib.maps
        job = maps.action(dict(op="start", mode="offline", dataset=key, resolution=.1))
        maps.thread.join(5)
        self.assertEqual(maps.status()["phase"], "ready", maps.status())
        saved = maps.action(dict(op="save", id=job["id"], name="仿真激光"))
        grid = maps.grid(saved["id"])
        self.assertEqual(grid["track"][-1], [25, -1])
        self.assertGreater(grid["cells"]["free"], 100)
        self.assertGreater(grid["cells"]["occupied"], 40)
        self.assertEqual(saved["origin"], "sim")
        self.assertEqual(saved["points"], grid["cells"]["occupied"])
        self.assertTrue(maps.cloud(saved["id"]))
        self.assertEqual(store.read_frames(key, 0)["frames"], frames)
        self.assertEqual(self.row(key)["sceneId"], "minexplore")
        row = self.row(saved["id"])
        self.assertEqual((row["source"], row["origin"], row["sceneId"], row["sceneVersion"]),
                         (key, "sim", "minexplore", "b"*64))
        self.assertEqual((row["frame"], row["version"]), ("map", grid["version"]))
        self.assertTrue(row["hasGrid"] and row["hasCloud"] and row["algorithm"])
        self.assertEqual((row["params"]["resolution"], row["params"]["beams"]), (.1, 180))
        job2 = maps.action(dict(op="start", mode="offline", dataset=key, resolution=.05))
        maps.thread.join(5)
        maps.action(dict(op="save", id=job2["id"], name="重建", parent=saved["id"]))
        rebuilt = self.row(job2["id"])
        self.assertEqual((rebuilt["parent"], rebuilt["revision"]), (saved["id"], 2))
        self.assertEqual(rebuilt["source"], key)
        self.assertNotEqual(rebuilt["version"], row["version"])
        self.assertEqual(self.row(saved["id"])["version"], grid["version"])
        self.assertEqual(rebuilt["sceneId"], "minexplore")
        records = activities.read()["items"]
        self.assertEqual([r["mapId"] for r in records], [rebuilt["id"], row["id"]])
        self.assertEqual(records[0]["version"], rebuilt["version"])
        self.assertEqual(records[0]["source"], key)
        self.lib.action(dict(op="trash", ids=[key]))
        self.assertEqual(self.row(job2["id"])["source"], key)
        self.assertFalse(self.row(job2["id"])["deleted"])

    def test_scene_annotation_flows_from_capture_to_map_and_cancel_keeps_original(self):
        key = "sim-" + uuid4().hex
        frames = [dict(elapsed=i / 10, truth=[0, 0, 0], pose=[0, 0, 0], scan=[2.] * 180) for i in range(4)]
        store.write_frames(dict(id=key, mode="manual", start=True, finish=True, frames=frames))
        maps = self.lib.maps
        for op in ("save", "discard"):
            job = maps.action(dict(op="start", mode="offline", dataset=key, resolution=.1))
            maps.thread.join(5)
            maps.action(dict(op=op, id=job["id"], name="重建"))
        cancelled, saved = activities.read()["items"]
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertNotIn("mapId", cancelled)
        k = saved["mapId"]
        self.assertFalse(self.row(k)["sceneId"])
        for scene in ("site-1", "site-2"):
            self.lib.action(dict(op="classify", ids=[key], sceneId=scene, scene=scene))
            self.assertEqual(self.row(k)["sceneId"], scene)
            self.assertTrue(self.row(k)["sceneLocked"])
            self.assertFalse(self.row(key)["sceneLocked"])
        self.assertEqual(store.read_frames(key, 0)["frames"], frames)
        other = "sim-" + uuid4().hex
        store.write_frames(dict(id=other, mode="manual", start=True, finish=True, frames=frames))
        self.lib.action(dict(op="classify", ids=[other], sceneId="site-3", scene="三楼"))
        job = maps.action(dict(op="start", mode="offline", dataset=other, resolution=.1))
        maps.thread.join(5)
        with self.assertRaisesRegex(ValueError, "所属场景不同"):
            maps.action(dict(op="save", id=job["id"], name="错误的版本", parent=k))
        self.assertEqual(maps.status()["phase"], "ready")
        maps.action(dict(op="save", id=job["id"], name="独立地图"))
        self.assertEqual(self.row(job["id"])["sceneId"], "site-3")

    def test_offline_mapping_rejects_missing_pose_and_scene_changes(self):
        for broken in [dict(pose=None), dict(scan=[2.] * 10), dict(scene="another")]:
            key = "sim-" + uuid4().hex
            frames = [dict(elapsed=i * .1, truth=[0, 0, 0], pose=[0, 0, 0],
                           scan=[1.] * 180) for i in range(4)]
            frames[-1].update(broken)
            store.write_frames(dict(id=key, mode="manual", start=True, finish=True, frames=frames))
            maps = self.lib.maps
            maps.action(dict(op="start", mode="offline", dataset=key, resolution=.05))
            maps.thread.join(5)
            self.assertEqual(maps.status()["phase"], "error", maps.status())
            self.assertEqual(activities.read()["items"][0]["status"], "failed")
            self.assertTrue(self.row(key)["mappingReason"])
            self.assertNotIn(key, [r["name"] for r in self.lib.recordings(simulation=True)])

    def test_simulation_persistence_and_import(self):
        key = "sim-" + uuid4().hex
        for n in range(3):
            batch = [
                dict(elapsed=i / 10, truth=[i, 0, 0], event="启动" if not i else "")
                for i in range(n * 48, (n + 1) * 48)
            ]
            store.write_frames(
                dict(id=key, mode="manual", frames=batch, start=n == 0, finish=n == 2)
            )
            self.assertEqual(store.read_frames(key, 0)["info"]["finished"], n == 2)
        page = store.read_frames(key, 6000)
        self.assertEqual(page["frames"][2]["truth"][0], 60)
        self.assertEqual(len(page["frames"]), 48)
        self.assertEqual(page["events"], [(0, "启动")])
        with self.assertRaises(ValueError):
            store.write_frames(dict(id=key, mode="manual", frames=[]))
        def interrupt(path, *args):
            path.write_bytes(b"incomplete")
            self.assertFalse(path.with_suffix(".zip").exists())
            raise OSError("disk full")

        with patch.object(self.lib, "export_resource", interrupt):
            failed = self.job(False, op="export", ids=[key], format="raw")
            with self.assertRaises(ValueError):
                self.lib.download(failed)
        export = self.job(op="export", ids=[key], format="raw")
        path = self.home / "exports" / (export + ".zip")
        with ZipFile(path) as z:
            self.assertEqual(len(z.read("frames.jsonl").splitlines()), 144)
        upload = self.upload({"package.zip": path.read_bytes()})
        self.job(op="import", upload=upload, name="仿真副本")
        copy = next(i for i in self.lib.listing()["items"] if i["name"] == "仿真副本")
        self.assertNotEqual(copy["id"], key)
        self.assertEqual(copy["origin"], "sim")
        self.assertEqual(store.read_frames(copy["id"], 6000)["frames"], page["frames"])

    def test_grid_origin_requires_matching_id_and_version(self):
        files = {"floor.pgm": b"P5\n2 2\n255\n\x00\x7f\xfe\xfe",
                 "floor.yaml": b"resolution: 0.05\norigin: [0,0,0]\n"}
        for name in ("甲区", "乙区"):
            self.job(op="import", upload=self.upload(files), name=name)
        a = next(row for row in self.lib.listing()["items"] if row["name"] == "甲区")
        self.lib.action(dict(op="classify", ids=[a["id"]], sceneId="site-a", scene="甲区", origin="real"))

        def record(**frame):
            key = "sim-" + uuid4().hex
            pose = [0, 0, 0]
            samples = [dict(elapsed=0, truth=pose, pose=pose, mapFrame="map", **frame)]
            store.write_frames(dict(id=key, mode="grid", start=True, finish=True, frames=samples))
            return self.row(key)

        self.assertFalse(record(mapId=a["version"]).get("source"))
        self.assertFalse(record(mapId="f"*64, sourceMapId=a["id"]).get("source"))
        match = record(mapId=a["version"], sourceMapId=a["id"])
        self.assertEqual((match["source"], match["sceneId"], match["origin"]), (a["id"], "site-a", "sim"))

    def test_import_grid_trash_restore_and_purge(self):
        files = {
            "floor.pgm": b"P5\n2 2\n255\n\x00\x7f\xfe\xfe",
            "floor.yaml": b"resolution: 0.05\norigin: [0,0,0]\n",
        }
        self.job(op="import", upload=self.upload(files), name="二楼")
        item = next(i for i in self.lib.listing()["items"] if i["name"] == "二楼")
        self.assertEqual(item["origin"], "unknown")
        self.assertTrue(item["plannable"])
        k = item["id"]
        self.assertEqual(self.lib.maps.grid(k)["pixels"], [254, 254, 0, 127])
        self.lib.action(dict(op="classify", ids=[k], sceneId="site-2", scene="二楼", origin="real"))
        self.assertEqual(self.row(k)["version"], self.lib.maps.grid(k)["version"])
        (store.find("maps", k)/"floor.yaml").write_bytes(files["floor.yaml"] + b"# changed\n")
        self.assertNotEqual(self.row(k)["version"], item["version"])
        self.assertEqual(self.row(k)["version"], self.lib.maps.grid(k)["version"])
        self.job(False, op="import", upload=self.upload(files), name="二楼")
        self.lib.action(dict(op="rename", ids=[k], name="会议室"))
        self.lib.action(dict(op="trash", ids=[k]))
        with self.assertRaises(ValueError):
            store.find("maps", k)
        self.lib.action(dict(op="restore", ids=[k]))
        self.assertEqual((self.row(k)["origin"], self.row(k)["scene"]), ("real", "二楼"))
        self.assertEqual(
            next(i for i in self.lib.listing()["items"] if i["id"] == k)["name"],
            "会议室",
        )
        self.lib.action(dict(op="trash", ids=[k]))
        with self.assertRaises(ValueError):
            self.lib.action(dict(op="purge", ids=[k]))
        self.lib.action(dict(op="purge", ids=[k], confirm=[k]))
        self.assertFalse((self.home / "maps" / k).exists())
        with self.assertRaises(ValueError):
            self.lib.action(dict(op="trash", ids=["walk"]))
        with self.assertRaises(ValueError):
            self.upload({"../unsafe.db3": b"bad"})

    def test_native_clouds_and_grid_roundtrip(self):
        import numpy as np
        cases = {
            "floor A (1).ply": b"ply\nformat ascii 1.0\ncomment survey\nelement vertex 2\nproperty float z\nproperty uchar red\nproperty float x\nproperty float y\nend_header\n3 234 1 2\n6 200 4 5\n",
            "scan.pcd": b"VERSION .7\nFIELDS x y z intensity normal_x normal_y normal_z curvature\nSIZE 4 4 4 4 4 4 4 4\nTYPE F F F F F F F F\nCOUNT 1 1 1 1 1 1 1 1\nWIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA ascii\n1 2 3 42 1 0 0 0\n4 5 6 19 0 1 0 0\n",
        }
        for filename, raw in cases.items():
            self.job(op="import", upload=self.upload({filename: raw}), name=filename)
            item = next(i for i in self.lib.listing()["items"] if i["name"] == filename)
            self.assertFalse(item["hasGrid"])
            self.assertTrue(item["planReason"])
            key = item["id"]
            self.assertEqual(np.frombuffer(self.lib.maps.cloud(key), "<f4").tolist(), [1,2,3,4,5,6])
            output = io.BytesIO()
            self.lib.maps.export(key, output)
            with ZipFile(output) as archive:
                self.assertEqual(archive.read(filename), raw)
        files = {"hall.pgm": b"P2\n# test\n3 1\n255\n0 90 255\n",
                 "survey.yml": b"image: hall.pgm\norigin: [1, 2, 0.4]\nresolution: 0.2\nnegate: 1\nfree_thresh: 0.4\noccupied_thresh: 0.8\n"}
        self.job(op="import", upload=self.upload(files), name="hall")
        key = next(i["id"] for i in self.lib.listing()["items"] if i["name"] == "hall")
        grid = self.lib.maps.grid(key)
        self.assertEqual(grid["pixels"], [254,254,0])
        self.assertEqual(grid["yaw"], .4)
        output = io.BytesIO()
        self.lib.maps.export(key, output)
        with ZipFile(output) as archive:
            for name, raw in files.items():
                self.assertEqual(archive.read(name), raw)

    def test_point_export_preserves_scalars_across_padded_rows(self):
        import struct
        import numpy as np
        from plyfile import PlyData
        from pypcd4 import PointCloud
        from sensors.schema import ROS

        names = ("x", "y", "z", "intensity", "ring", "timestamp")
        field = ROS.types["sensor_msgs/msg/PointField"]
        fields = [field(k, o, t, 1) for k, t, o in zip(names, (7,7,7,7,4,8), (0,4,8,12,16,18))]
        raw = struct.pack(">ffffHd2x", 1, 2, 3, 42, 300, 123456.123456)
        header = ROS.types["std_msgs/msg/Header"](ROS.types["builtin_interfaces/msg/Time"](1, 0), "lidar")
        typename = "sensor_msgs/msg/PointCloud2"
        msg = ROS.types[typename](header, 2, 1, fields, True, 26, 28, np.frombuffer(raw*2, "u1"), True)
        writer = Recorder()
        writer.start([CLOUD])
        try:
            writer.push(CLOUD, ROS.serialize_cdr(msg, typename), 1700000000000000000)
        finally:
            writer.stop()
        for fmt in ("pcd", "ply"):
            job = self.job(op="export", ids=[writer.detail["dataset"]], format=fmt)
            with ZipFile(self.home / "exports" / (job + ".zip")) as z:
                buf = io.BytesIO(z.read("00000000." + fmt))
                data = PlyData.read(buf)["vertex"].data if fmt == "ply" else PointCloud.from_fileobj(buf).pc_data
                self.assertEqual(data.dtype.names, names)
                self.assertEqual(data.tolist(), [(1,2,3,42,300,123456.123456)] * 2)

    def test_split_and_seek(self):
        sample = next((ROOT / "sensor-recordings").glob("as2-*/*.db3"), None)
        if not sample:
            self.skipTest("No local lidar fixture")
        with open_recording(sample) as db:

            def first(topic):
                return db.execute(
                    "SELECT data FROM messages m JOIN topics t ON t.id=m.topic_id WHERE t.name=? LIMIT 1",
                    (topic[2:],),
                ).fetchone()[0]

            cloud, imu = first(CLOUD), first(LASER_IMU)
        writer = Recorder()
        writer.start([CLOUD, LASER_IMU])
        self.assertEqual(writer.directory, self.home / "recordings")
        writer.detail["limit"] = 9 * 1024**2
        count = 70 * 1024**2 // len(cloud) + 1
        try:
            for i in range(count):
                if writer.pending > 16 * 1024**2:
                    import time

                    for _ in range(100):
                        if writer.pending < 8 * 1024**2:
                            break
                        time.sleep(0.01)
                stamp = 1700000000000000000 + i * 500000000
                writer.push(CLOUD, cloud, stamp)
                writer.push(LASER_IMU, imu, stamp + 1000000)
        finally:
            writer.stop()
        self.assertFalse(writer.detail["error"])
        self.assertEqual(writer.detail["dropped"], 0)
        self.assertGreater(writer.detail["parts"], 1)
        key = writer.detail["dataset"]
        with Reader(store.find("recordings", key)) as reader:
            self.assertEqual(sum(1 for _ in reader.messages()), count * 2)
        page, clouds = recording(key, at=13000, include_clouds=False)
        self.assertTrue(page["partial"])
        self.assertEqual(page["streams"][0]["total"], count)
        self.assertEqual(clouds, [])
        self.assertTrue(cloud_frame(key, count).size)
        self.assertLess(len(page["streams"][0]["events"]), count)
