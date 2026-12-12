from pathlib import Path
import base64
import hashlib
import json
import math
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from lab.nav2 import Preview


class PreviewTests(unittest.TestCase):
    def test_map_pairing_and_planner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            runner = Mock()
            p = Preview(d, runner)
            self.assertFalse(p.snapshot()["available"])
            (d/"room.yaml").write_bytes(b"test")
            (d/"room.pgm").write_bytes(b"cells")
            key = hashlib.sha256(b"testcells").hexdigest()
            grid = dict(source="slam_toolbox", id=key, simulation=True, resolution=.1, origin=[0,0,0],
                        width=2, height=2, pixels=base64.b64encode(bytes([0,205,254,254])).decode())
            (d/"grid.json").write_text(json.dumps(grid))
            (d/"preview.json").write_text(json.dumps(dict(id="old", source="nav2_navfn", simulation=True)))
            self.assertIsNone(p.snapshot()["preview"])
            for x, y in ((.01,.11),(.15,.12),(-1,0),(0,float("nan"))):
                with self.assertRaises(ValueError):
                    p.start(dict(map_id=key,x=x,y=y,yaw=0))
            runner.assert_not_called()
            p.start(dict(map_id=key, x=.15, y=.03, yaw=90))
            p.thread.join()
            self.assertEqual(runner.call_args.args[0][-7:],
                             ["localization","--revision",key,"--goal","0.15","0.03",str(math.pi/2)])
            (d/"room.pgm").write_bytes(b"changed")
            self.assertFalse(p.snapshot()["available"])
