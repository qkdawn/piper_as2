"""Offline library tests. All imports, recordings and deletions use temporary roots."""

import io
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
        self.assertEqual(store.read_frames(copy["id"], 6000)["frames"], page["frames"])

    def test_import_grid_trash_restore_and_purge(self):
        files = {
            "floor.pgm": b"P5\n2 2\n255\n\x00\x7f\xfe\xfe",
            "floor.yaml": b"resolution: 0.05\norigin: [0,0,0]\n",
        }
        self.job(op="import", upload=self.upload(files), name="二楼")
        item = next(i for i in self.lib.listing()["items"] if i["name"] == "二楼")
        k = item["id"]
        self.assertEqual(self.lib.maps.grid(k)["pixels"], [254, 254, 0, 127])
        self.job(False, op="import", upload=self.upload(files), name="二楼")
        self.lib.action(dict(op="rename", ids=[k], name="会议室"))
        self.lib.action(dict(op="trash", ids=[k]))
        with self.assertRaises(ValueError):
            store.find("maps", k)
        self.lib.action(dict(op="restore", ids=[k]))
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
