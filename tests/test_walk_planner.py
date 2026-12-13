from pathlib import Path
import sys
import tempfile
import unittest
import json
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import walk


class OfflineMapTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        meta = dict(width=2, height=2, resolution=.05, origin=[-1, 0],
                    cells=dict(occupied=1, free=2, unknown=1))
        (self.root / "grid.json").write_text(json.dumps(meta))
        (self.root / "map.pgm").write_bytes(b"P5\n2 2\n255\n"+bytes([0, 127, 254, 254]))
        (self.root / "map.yaml").write_text(
            "image: map.pgm\nmode: trinary\nresolution: 0.05\norigin: [-1,0,0]\n"
            "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n")

    def test_coordinates(self):
        self.assertEqual(walk.read_map(self.root)["pixels"], [254, 254, 0, 127])

    def test_truncated(self):
        (self.root / "map.pgm").write_bytes(b"P5\n2 2\n255\n")
        with self.assertRaises(ValueError):
            walk.read_map(self.root)

    def test_unknown_transform(self):
        f = self.root / "map.yaml"
        f.write_text(f.read_text().replace("[-1,0,0]", "[-1,0,1]"))
        with self.assertRaises(ValueError):
            walk.read_map(self.root)

    def test_allowlist(self):
        self.assertEqual(walk.asset("/walk/../dashboard.py")[0], 404)
        self.assertEqual(walk.asset("/walk")[0], 200)
