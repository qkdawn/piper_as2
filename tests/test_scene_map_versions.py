"""Exercise the same digest as the Nav2 supervisor without launching a simulator."""
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"web"))
from lab.map_archive import activate, preserve, read_version, source, version, versions
from sensors import scene_maps
from lab.mission import MissionRunner, navigation_map


class NativeVersions(unittest.TestCase):
    def test_rebuilding_preserves_previous_files_and_rejects_stale_surveys(self):
        scene = dict(id="arena", name="室内实验场")
        with tempfile.TemporaryDirectory() as tmp, patch("resource_store.roots", return_value=[Path(tmp)]):
            current = Path(tmp)/"arena"
            current.mkdir()
            config = b"image: room.pgm\nresolution: 0.05\norigin: [0,0,0]\n"
            grid = b"P5\n2 2\n255\n" + bytes([0, 254, 254, 0])
            meta = dict(scene="d"*64, id=hashlib.sha256(config+grid).hexdigest())
            (current/"room.yaml").write_bytes(config)
            (current/"room.pgm").write_bytes(grid)
            (current/"survey.json").write_text(json.dumps(meta))
            fingerprint = navigation_map(scene, dict(meta, phase="ready", map=True))
            self.assertEqual(version(scene, meta), fingerprint)
            self.assertNotEqual(version(dict(scene, id="other"), meta), fingerprint)
            for _ in range(2):
                preserve(current, scene)
            previous = Path(tmp)/"scene-maps"/"arena"/fingerprint
            self.assertEqual(source(previous), source(current))
            (current/"room.pgm").write_bytes(grid+b"x")
            with self.assertRaises(ValueError):
                preserve(current, scene)
            self.assertEqual((previous/"room.pgm").read_bytes(), grid)

    def test_cloud_round_trip_and_integrity(self):
        scene = dict(id="arena", name="室内实验场", version="f"*64)
        with tempfile.TemporaryDirectory() as tmp, patch("resource_store.roots", return_value=[Path(tmp)]), \
                patch.object(scene_maps, "WORK", Path(tmp)), patch.object(scene_maps, "catalog", return_value=[scene]):
            current = Path(tmp)/"arena"
            current.mkdir()
            config = b"image: room.pgm\nresolution: 0.05\norigin: [0,0,0]\n"
            grid = b"P5\n2 2\n255\n"+bytes([0, 254, 254, 0])
            (current/"room.pgm").write_bytes(grid)

            def save(yaml, **extra):
                meta = dict(scene=scene["version"], id=hashlib.sha256(yaml+grid).hexdigest(), **extra)
                (current/"room.yaml").write_bytes(yaml)
                (current/"survey.json").write_text(json.dumps(meta))
                return version(scene, meta)

            def archived(key):
                return next(versions(current, [scene], digest=key))

            old = save(config)
            preserve(current, scene)
            raw = (b"VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH 100\n"
                   b"HEIGHT 1\nVIEWPOINT 0 0 0 1 0 0 0\nPOINTS 100\nDATA binary\n"+bytes(1200))
            path = current/"fastlio.pcd"
            path.write_bytes(raw)
            (current/"survey.json").unlink()
            with self.assertRaises(ValueError):
                activate(current, archived(old))
            self.assertEqual(path.read_bytes(), raw)
            cloud = b"# fastlio.pcd sha256="+hashlib.sha256(raw).hexdigest().encode()+b"\n"+config
            for invalid, extra in ((config, {}), (config, dict(algorithm="FAST-LIO2", points=100)),
                                   (cloud, {}), (cloud, dict(algorithm="FAST-LIO2", points=101))):
                save(invalid, **extra)
                with self.assertRaises(ValueError):
                    source(current)
            key = save(cloud, algorithm="FAST-LIO2", points=100)
            self.assertNotEqual(key, old)
            path.unlink()
            with self.assertRaises(ValueError):
                preserve(current, scene)
            path.write_bytes(raw[:-1]+b"x")
            with self.assertRaises(ValueError):
                preserve(current, scene)
            path.write_bytes(raw)
            self.assertFalse(archived(old).compatible)
            with self.assertRaisesRegex(ValueError, "重新建图"):
                activate(current, archived(old))
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(read_version(current, scene).digest, key)
            preserve(current, scene)
            path.unlink()
            save(config)
            legacy = MissionRunner(current)
            legacy.scene = scene
            legacy.load()
            self.assertIsNone(legacy.snapshot()["mapId"])
            self.assertIn("重新建图", legacy.snapshot()["note"])
            self.assertEqual([m["mapId"] for m in legacy.maps()["items"]], [key])
            meta = next(scene_maps.records([scene], "slam-"+old))[0]
            self.assertFalse(meta["plannable"])
            self.assertIn("重新建图", meta["planReason"])
            activate(current, archived(key))
            self.assertEqual(path.read_bytes(), raw)
            meta, _, files = next(scene_maps.records([scene], "slam-"+key))
            self.assertEqual((meta["algorithm"], meta["hasCloud"], meta["points"]), ("FAST-LIO2", True, 100))

            def get(digest, **params):
                return scene_maps.get(SimpleNamespace(query_params=dict(id="slam-"+digest, **params)))

            self.assertEqual(get(old, cloud="1").status_code, 404)
            self.assertEqual(get(key, cloud="1").body, raw)
            with ZipFile(BytesIO(get(key, export="1").body)) as zipped:
                self.assertEqual({name:zipped.read(name) for name in zipped.namelist()}, files)
            with ZipFile(BytesIO(get(old, export="1").body)) as zipped:
                self.assertEqual(sorted(zipped.namelist()), ["room.pgm", "room.yaml"])
