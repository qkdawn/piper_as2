"""Exercise patrol persistence through both loopback entry points without device access."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.as2_fixture import LoopbackCase, isolated_dashboard, running

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
from runtime_config import DDS_PYTHON


@unittest.skipUnless(DDS_PYTHON.is_file() and (ROOT / ".cache/sdk2py").is_dir(), "Requires DDS runtime")
class PatrolStore(LoopbackCase):
    def test_persist_reuse_and_guard_map(self):
        path = "/sensors/patrols"
        binding = dict(kind="scene", id="minexplore", name="MineXplore · 智利铜矿", version="a"*64, frame="map")
        first = dict(binding=binding, name="巷道口", x=1., y=2., yaw=None)
        with TemporaryDirectory() as home, patch.dict(os.environ, AS2_RESOURCE_HOME=home):
            with running(isolated_dashboard()) as self.app:
                self.assertEqual(self.request(path)["revision"], 0)
                point = dict(op="point", item=first, revision=0)
                self.request(path, point, Origin=None, expected=403)
                one = self.request(path, point)["saved"]
                self.request(path, dict(point, item=dict(first, name="并发更新")), expected=400)
                other = dict(point=dict(name="交叉口", x=6., y=5., yaw=90), action="dwell")
                shared = dict(pointId=one["id"], action="dwell")
                route = dict(name="北巷巡检", loops=2, binding=binding, stops=[shared, other])

                def save(item, revision=1, expected=200):
                    return self.request(path, dict(op="route", revision=revision, item=item), expected=expected)

                # A late invalid reference cannot leave an orphan inline point behind.
                for mismatch in (dict(version="b"*64), dict(frame="odom"), dict(id="niosh-ex")):
                    save(dict(route, binding={**binding, **mismatch}, stops=[other, shared]), expected=400)
                for broken in (dict(loops=9), dict(stops=[other]), dict(stops=[other, dict(shared, action="snapshot")])):
                    save(dict(route, **broken), expected=400)
                self.assertEqual(self.request(path)["points"], [one])
                a = save(route)["saved"]
                second = a["stops"][1]
                b = save(dict(route, name="北巷回程", loops=1, stops=[second, shared]), 2)["saved"]
                self.assertEqual(len(self.request(path)["points"]), 2)
                self.assertEqual(a["stops"], b["stops"][::-1])
                self.request(path, dict(op="delete", kind="point", id=one["id"], revision=3), expected=400)
                self.request(path, dict(op="point", item=dict(one, binding=dict(binding, version="c"*64)), revision=3), expected=400)
                self.request(path, dict(op="point", item=dict(one, x=1.5), revision=3))
                # Payload intentionally exceeds the default limit for control messages.
                run = dict(name=a["name"], binding=binding, routeId=a["id"], status="completed", environment="sim",
                           completed=4, total=4, duration=38.4, track=[[i/100, (i/200)**2] for i in range(300)])
                self.request(path, dict(op="result", item=dict(run, environment="real")), expected=400)
                run_id = self.request(path, dict(op="result", item=run))["id"]
                # The same labels are valid on a different map. Station actions
                # belong to the route and do not change the referenced point.
                floor = dict(kind="grid", id="test-floor", name="室内地图", version="b"*64, frame="map")
                stops = [dict(point=dict(name="入口", x=2.05, y=2.05), action="wait"),
                         dict(point=dict(name="交叉口", x=4.05, y=2.55), action="snapshot")]
                grid = save(dict(route, name="楼内巡检", binding=floor, stops=stops), 4)["saved"]
            with running(isolated_dashboard()) as self.app:
                store = self.request(path)
                self.assertEqual(store["revision"], 5)
                self.assertEqual(store["routes"], [a, b, grid])
                self.assertEqual(store["points"][0]["x"], 1.5)
                self.assertNotIn("track", store["results"][0])
                if os.getenv("AS2_TEST_BROWSER") == "1":
                    subprocess.run(["node", "tests/browser-patrol-assets.cjs", str(self.app.server_port)],
                                   cwd=ROOT, check=True, timeout=45)
                self.request(path, dict(op="delete", kind="route", id=a["id"], revision=5))
                self.assertEqual(self.request(path+"?id="+run_id)["track"], run["track"])
                old = grid["stops"][0]["pointId"]
                stops[0]["point"]["x"] = .5
                saved = save(dict(grid, stops=[stops[0], grid["stops"][1]]), 6)
                moved = saved["saved"]["stops"][0]["pointId"]
                points = {p["id"]: p for p in saved["points"]}
                self.assertEqual((points[old]["x"], points[moved]["x"]), (2.05, .5))
                self.assertNotEqual(points[old]["name"], points[moved]["name"])
