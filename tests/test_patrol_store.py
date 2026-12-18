"""Exercise patrol persistence through both loopback entry points without device access."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.as2_fixture import LoopbackCase, isolated_dashboard, running

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
from runtime_config import DDS_PYTHON


class NearbyResults(unittest.TestCase):
    def test_round_trip_nearby_stops(self):
        import resource_store
        from sensors import patrol_store
        binding = dict(kind="scene", id="arena", name="室内", version="a"*64, frame="map")
        stops = [dict(loop=i, station=2, goal=[2, 0], actual=[1.95, 0], distance=.05, reason="目标附近可达")
                 for i in (1, 2)]
        data = dict(binding=binding, name="巡检", status="completed", environment="sim",
                    completed=4, total=4, track=[[0, 0]], nearby=stops)
        with TemporaryDirectory() as folder, patch.object(resource_store, "HOME", Path(folder)):
            command = patrol_store.Append.model_validate_json(json.dumps(dict(op="result", item=data)))
            key = patrol_store.apply(command)["id"]
            self.assertEqual(patrol_store.read(key)["nearby"], stops)
            self.assertEqual(patrol_store.read()["results"][0]["nearby"], stops)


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
                           completed=4, total=4, duration=38.4, track=[[i/100, (i/200)**2] for i in range(300)],
                           commands=[[.1, "nav", .1, -.3, 0.], [.2, "actual", .05, -.2, 0.]],
                           evaluation=dict(controlHz=None, lateralM=1.2, minScanClearanceM=-.01),
                           plan=[[0, 0], [3, 2]], speedMax=.35, travel=4., uncertaintyMax=.07, contacts=2,
                           telemetry=[[i*.1, .3, .05, i//100] for i in range(300)])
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
                self.assertEqual(store["points"][0]["created"], one["created"])
                self.assertNotIn("track", store["results"][0])
                self.assertNotIn("commands", store["results"][0])
                detail = self.request(path+"?id="+run_id)
                for key in ("commands", "evaluation"):
                    self.assertEqual(detail[key], run[key])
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

    def test_archive_references_legacy_runs_and_atomic_batches(self):
        path = "/sensors/patrols"
        with TemporaryDirectory() as home, patch.dict(os.environ, AS2_RESOURCE_HOME=home):
            with running(isolated_dashboard()) as self.app:
                def read():
                    return self.request(path+"?deleted=1")

                def change(op, selection, expected=200, **fields):
                    rows = [dict(type=kind, id=row["id"]) for kind, row in selection]
                    args = dict(revision=read()["revision"], op=op, rows=rows)
                    return self.request(path, {**args, **fields}, expected=expected)

                binding = dict(kind="scene", id="arena", name="室内", version="f"*64, frame="map")
                stops = [dict(point=dict(name="站"+str(i), x=i, y=0), action="dwell") for i in range(2)]
                a = dict(name="路线 A", loops=1, binding=binding, stops=stops)
                first = self.request(path, dict(op="route", revision=0, item=a))
                point, other = [("point", p) for p in first["points"]]
                route = ("route", first["saved"])
                b = dict(a, name="路线 B", stops=route[1]["stops"][::-1])
                second = ("route", self.request(path, dict(op="route", revision=1, item=b))["saved"])
                run = dict(name="路线 A", binding=binding, routeId=route[1]["id"], status="completed", environment="sim",
                           completed=2, total=2, source="sim-"+"c"*32, track=[[0, 0], [1, 0]], plan=[[0, 0], [1, 0]],
                           speedMax=.35, uncertaintyMax=.09, contacts=2, travel=1.,
                           telemetry=[[0, 0, .09, 0], [5, .35, .05, 2]])
                self.request(path, dict(op="result", item=dict(run, telemetry=[])), expected=400)
                result = ("result", self.request(path, dict(op="result", item=run)))
                key = result[1]["id"]
                self.assertNotIn("plan", result[1])
                bundle = change("export", [route, result])
                self.assertEqual(len(bundle["points"]), 2)
                for field in ("plan", "track", "telemetry", "source"):
                    self.assertEqual(bundle["results"][0][field], run[field])

                change("purge", [point], 400)
                change("trash", [point, route, result], 400)  # Second route still needs both points.
                self.assertFalse(any(x["deleted"] for x in read()["results"]))
                change("rename", [point], 400, name=other[1]["name"])
                change("trash", [route, route], 400)
                change("rename", [route, second], 400, name="错误的批量重命名")
                change("rename", [result], name="复核结果")
                change("trash", [result], 400, revision=2)
                change("trash", [point, route, second, result])
                self.assertTrue(read()["results"][0]["deleted"])
                self.assertEqual(len(self.request(path)["points"]), 1)
                self.assertEqual(self.request(path)["routes"], [])
                self.request(path+"?id="+key, expected=400)
                change("restore", [route], 400)  # No implicit restoration.
                change("purge", [point, route], 400)  # A trashed route still needs its points.
                # Creating a replacement with the same name is allowed, but restoring
                # the deleted point must not silently overwrite or rename either one.
                change("rename", [other], name=point[1]["name"])
                change("restore", [result, route, second, point], 400)
                self.assertTrue(read()["results"][0]["deleted"])
                self.request(path, dict(op="point", item=point[1], revision=read()["revision"]), expected=400)
                change("rename", [other], name=other[1]["name"])
                change("restore", [result, route, second, point])
                self.assertEqual(self.request(path+"?id="+key)["name"], "复核结果")
                change("trash", [point, route, second])
                change("purge", [point, second, route])
                self.assertEqual(read()["routes"], [])
                self.assertEqual(self.request(path+"?id="+key)["track"], run["track"])

                # Simulate a catalog written before telemetry and recycle bin support.
                with closing(sqlite3.connect(Path(home)/"catalog.db")) as db, db:
                    db.execute("UPDATE patrol_results SET track=? WHERE id=?", (json.dumps(run["track"]), key))
                legacy = self.request(path+"?id="+key)
                self.assertEqual(legacy["track"], run["track"])
                self.assertNotIn("telemetry", legacy)
                change("trash", [result])
                change("purge", [result])
                self.assertEqual(read()["results"], [])
