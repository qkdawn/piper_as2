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

    def test_walk_grid_against_nav2_layout(self):
        from types import SimpleNamespace as Value
        import runpy

        check = Path(__file__).resolve().parents[1] / "ros2_ws/check_walk_grid.py"
        verify = runpy.run_path(str(check))["verify"]
        info = Value(width=2, height=2, resolution=.05, origin=Value(position=Value(x=-1, y=0)))
        verify(Value(info=info, data=[0, 0, 100, -1]), self.root)
        with self.assertRaisesRegex(ValueError, "grid mismatch"):
            verify(Value(info=info, data=[100, -1, 0, 0]), self.root)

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
        for name in ("", "index.html"):
            self.assertEqual(walk.asset("/walk/" + name)[0], 200)
        for name in ("style.css", "data.js", "planner.js", "ui.js", "../dashboard.py"):
            self.assertEqual(walk.asset("/walk/" + name)[0], 404)

    def test_export_is_self_contained(self):
        target = self.root / "planner.html"
        data = walk.page_data(self.root)
        walk.export(target, self.root)
        html = target.read_text(encoding="utf8")
        self.assertNotRegex(html, r"<script[^>]+src=|<link[^>]+href=")
        encoded = html.split('id="grid">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(encoded), data)

    def test_replay_bound_to_both_maps(self):
        import hashlib
        raw = b"reference"
        (self.root/"map.ply").write_bytes(raw)
        data = dict(grid=walk.read_map(self.root)["version"], reference=hashlib.sha256(raw).hexdigest(),
                    matches=[{}]*12, offline_only=True, xy=[0, 0], prior=[0, 0],
                    yaw=0, rmse=.025, radius=.03)
        report = self.root/"relocalization.json"
        report.write_text(json.dumps(data))
        self.assertIn("replay", walk.page_data(self.root))
        for key in ("grid", "reference"):
            report.write_text(json.dumps({**data, key: "other"}))
            self.assertNotIn("replay", walk.page_data(self.root))
        report.write_text(json.dumps({**data, "matches": []}))
        self.assertNotIn("replay", walk.page_data(self.root))
