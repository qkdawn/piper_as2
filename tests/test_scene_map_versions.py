"""Exercise the same digest as the Nav2 supervisor without launching a simulator."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"web"))
from lab.map_archive import preserve, source, version
from lab.mission import navigation_map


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
