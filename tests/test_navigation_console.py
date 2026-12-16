import hashlib
import json
import math
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from tests.as2_fixture import LoopbackCase

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"web"))
import resource_store
from navigation import Console
from worker_io import launch
from lab.mission import MissionRunner


class NavigationTests(LoopbackCase):
    def test_outdated_page_does_not_start_a_simulation(self):
        with TemporaryDirectory() as folder:
            runner=MissionRunner(Path(folder))
            status, reply=runner.request(dict(op="launch",run=None,sent_ms=time.time()*1000))
            self.assertEqual(status,409)
            self.assertIn("刷新页面",reply["error"])
            self.assertIsNone(runner.worker)
            self.assertEqual(runner.revision,0)

    def test_navigation_page_serves_built_module_without_starting_mission(self):
        server = self.serve(Console(0))
        self.assertEqual(server.navigation.work.relative_to(Path(__file__).resolve().parents[1]),
                         Path(".cache/ros-lab/lyrical/runtime/arena"))
        for url in ("/", "/navigation"):
            html = self.request(url).decode()
            entry = re.search(r'<script type="module"[^>]* src="(/assets/[^"]+\.js)"', html)
            self.assertIsNotNone(entry)
            script, headers = self.request(entry.group(1), with_headers=True)
            self.assertEqual(headers.get_content_type(), "text/javascript")
            self.assertTrue(script)
        self.assertIsNone(server.navigation.worker)

    def test_archive_can_recover_partial_recording_without_starting_mission(self):
        server = self.serve(Console(0))
        with TemporaryDirectory() as folder, patch.object(resource_store, "HOME", Path(folder)):
            path = "/api/archive"
            self.assertEqual(self.request(path), {"tasks": [], "path": folder})
            key = "sim-" + "1"*32
            frame = dict(truth=[0, 0, 0], elapsed=0, scan=[0]*150, event="开始实验")
            batch = dict(id=key, mode="manual", start=True, frames=[frame])
            self.request(path, batch, Origin="https://example.org", expected=403)
            self.assertFalse(self.request(path, batch)["finished"])
            self.assertEqual(resource_store.read_frames(key, 0)["frames"], [frame])
            final = self.request(path, dict(id=key, mode="auto", finish=True, frames=[]))
            self.assertEqual(final["mode"], "mixed")
            self.assertTrue(final["finished"])
            self.request(path, {"op": "launch"}, expected=400)
            self.assertIsNone(server.navigation.worker)

    def test_early_exit_releases_pipes_and_allows_manual_restart(self):
        with TemporaryDirectory() as folder, patch("lab.mission.launch") as start:
            runner = MissionRunner(Path(folder))
            self.assertFalse(runner.snapshot()["replay_available"])
            start.return_value = failed = launch([sys.executable, "-c", "exit(1)"])
            runner.start(False)
            self.assertEqual(start.call_args.args[0][-2:], ["--lyrical", "mission"])
            runner.reader.join(5)
            self.assertEqual(runner.health()["status"], "failed")
            self.assertTrue(failed.stdin.closed and failed.stdout.closed)
            start.return_value = child = launch([sys.executable, "-c", "import sys; sys.stdin.read()"])
            try:
                runner.start(True)
                self.assertEqual(start.call_args.args[0][-3:], ["--lyrical", "mission", "--rebuild"])
                self.assertTrue(runner.health()["running"])
                with self.assertRaises(ValueError):
                    runner.start(False)
            finally:
                runner.close()
            self.assertIsNotNone(child.poll())
            self.assertIsNone(runner.worker)
            with self.assertRaises(ValueError):
                runner.start(False)

    def test_replay_availability_tracks_the_current_map(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path/"room.yaml").write_bytes(b"map")
            (path/"room.pgm").write_bytes(b"cells")
            demo = dict(id=hashlib.sha256(b"mapcells").hexdigest(), frames=[{"phase": "ready"}])
            (path/"demo.json").write_text(json.dumps(demo), encoding="utf8")
            runner = MissionRunner(path)
            self.assertTrue(runner.snapshot()["replay_available"])
            (path/"room.pgm").write_bytes(b"updated")
            runner.load()
            self.assertFalse(runner.snapshot()["replay_available"])

    def test_map_binding_survives_relaunch_but_not_changed_scene_or_grid(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "room.yaml").write_bytes(b"origin: [0, 0, 0]")
            (work / "room.pgm").write_bytes(b"cells")

            def seed(scene):
                digest = hashlib.sha256((work / "room.yaml").read_bytes()+(work / "room.pgm").read_bytes())
                data = dict(id=digest.hexdigest(), scene=scene, map={"w": 1})
                (work / "seed.json").write_text(json.dumps(data))
                return MissionRunner(work).snapshot()

            self.assertIsNone(MissionRunner(work).snapshot()["mapId"])
            offline = seed("a"*64)
            key = offline["mapId"]
            self.assertRegex(key, "[0-9a-f]{64}$")
            self.assertNotEqual(key, offline["id"])
            self.assertEqual(offline["mapFrame"], "map")
            current = MissionRunner(work)
            current.frame.update(phase="ready", sceneVersion="a"*64)
            self.assertEqual(current.snapshot()["mapId"], key)
            current.frame.update(phase="mapping")
            self.assertIsNone(current.snapshot()["mapId"])
            self.assertNotEqual(seed("b"*64)["mapId"], key)
            (work / "room.pgm").write_bytes(b"changed")
            self.assertIsNone(MissionRunner(work).snapshot()["mapFrame"])
            self.assertNotEqual(seed("a"*64)["mapId"], key)
            (work / "room.pgm").write_bytes(b"cells")
            (work / "room.yaml").write_bytes(b"origin: [0, 1, 0]")
            self.assertNotEqual(seed("a"*64)["mapId"], key)

    def test_versioned_patrol_and_relocalization_use_current_stopped_instance(self):
        with TemporaryDirectory() as folder:
            runner = MissionRunner(Path(folder))
            runner.worker = Mock()
            runner.run = "same"
            runner.frame = dict(phase="ready", id="1"*64, sceneVersion="2"*64, speed=0., yaw_rate=0.,
                                map=dict(w=4, h=1, x=0, y=0, res=1, cells="ABj/ZA=="))
            key = runner.snapshot()["mapId"]
            station = dict(x=.5, y=.5, yaw=0)
            route = dict(waypoints=[station, dict(station, x=1.5)])

            def call(op, **extra):
                payload = dict(op=op, run="same", revision=runner.revision, sent_ms=time.time()*1000,
                               mapId=key, mapFrame="map", **station, **route)
                return runner.request({**payload, **extra})[0]

            for op, phase in (("plan","ready"), ("patrol","ready"), ("go","preview"),
                              ("resume","paused"), ("relocalize","paused")):
                runner.frame["phase"] = phase
                self.assertEqual(call(op, mapId="3"*64), 409)
                self.assertEqual(call(op, mapFrame="odom"), 409)
            for loops in (0, 9, True, 1.5, "2"):
                self.assertEqual(call("patrol", loops=loops), 409)
            runner.frame.update(phase="running")
            self.assertEqual(call("relocalize"), 409)
            runner.frame.update(phase="paused", yaw_rate=.1)
            self.assertEqual(call("relocalize"), 409)
            runner.worker.stdin.write.assert_not_called()
            runner.frame.update(yaw_rate=0.)
            self.assertEqual(call("relocalize"), 200)
            self.assertEqual(json.loads(runner.worker.stdin.write.call_args.args[0]), {"op": "relocalize"})
            self.assertEqual(runner.snapshot()["mapId"], key)
            self.assertEqual(call("patrol", loops=8), 200)
            self.assertEqual(json.loads(runner.worker.stdin.write.call_args.args[0])["loops"], 8)

    def test_only_explicit_resume_restarts_automatic_survey(self):
        with TemporaryDirectory() as folder:
            runner = MissionRunner(Path(folder))
            runner.worker = Mock()
            runner.run = "survey"
            runner.frame = dict(phase="boot")

            def call(op):
                return runner.request(dict(op=op, run="survey", revision=runner.revision, sent_ms=time.time()*1000))

            self.assertEqual(call("pause")[0], 200)
            runner.frame.update(phase="mapping", autoSurvey=True, surveyPaused=False)
            self.assertEqual(call("resume")[0], 409)
            self.assertEqual(call("pause")[0], 200)
            runner.frame.update(surveyPaused=True)
            self.assertTrue(runner.snapshot()["surveyPaused"])
            self.assertEqual(call("save_map")[0], 409)
            self.assertEqual(call("drive")[0], 409)
            self.assertEqual(call("pause")[0], 200)
            self.assertEqual(call("resume"), (200, {"revision": 4}))
            runner.frame.update(autoSurvey=False, manualMapping=True)
            self.assertEqual(call("resume")[0], 409)
            self.assertEqual([json.loads(c.args[0])["op"] for c in runner.worker.stdin.write.call_args_list],
                             ["pause", "pause", "pause", "resume"])

    def test_patrol_validates_the_entire_route_before_preview(self):
        runner = self.serve(Console(0)).navigation
        runner.frame = dict(phase="ready", map=dict(w=4, h=1, x=0, y=0, res=1, cells="ABj/ZA=="))
        runner.run, runner.watch = "current", "old"
        first = dict(x=.5, y=.5, yaw=-90)
        last = dict(x=1.5, y=.5, yaw=180)

        def patrol(points, **overrides):
            data = dict(op="patrol", waypoints=points, run="current", revision=0, sent_ms=time.time()*1000)
            data.update(overrides)
            return data

        with patch.object(runner, "worker", Mock()) as worker:
            for invalid in ([], [first], [first]*17, [first, []], [first, dict(x=1, y=.5)]):
                self.request("/api/control", patrol(invalid), expected=409)
            for bad in (dict(x=2.5), dict(x=3.5), dict(x=4.5), dict(y=-.1), dict(yaw=181),
                        dict(x=True), dict(y="0"), dict(yaw=float("nan"))):
                error = self.request("/api/control", patrol([first, {**last, **bad}]), expected=409)
                self.assertIn("第 2 个巡检点", error["error"])
            for stale in (dict(run="old"), dict(sent_ms=0), dict(revision=1)):
                self.request("/api/control", patrol([first, last], **stale), expected=409)
            runner.frame["phase"] = "running"
            self.request("/api/control", patrol([first, last]), expected=409)
            self.assertEqual((runner.revision, runner.watch), (0, "old"))
            worker.stdin.write.assert_not_called()

            runner.frame["phase"] = "paused"
            request = patrol([first, last, dict(first, yaw=None), dict(last, yaw=0)]*4)
            with ThreadPoolExecutor(2) as clients:
                attempts = [clients.submit(self.http, "/api/control", request) for _ in range(2)]
                replies = dict(attempt.result() for attempt in attempts)
            self.assertEqual(replies.get(200), {"revision": 1})
            self.assertIn(409, replies)
            self.assertIsNone(runner.watch)
            self.request("/api/state", **{"X-Simulation-Watch": "old"})
            worker.stdin.write.assert_called_once()
            poses = [[.5, .5, -math.pi/2], [1.5, .5, math.pi], [.5, .5, None], [1.5, .5, 0.]]*4
            self.assertEqual(json.loads(worker.stdin.write.call_args.args[0]), {"op": "patrol", "waypoints": poses,
                                                                              "loops": 1})
            runner.frame.update(phase="preview", waypoints=poses, waypoint_index=0, completed=0, route_ids=[1, 2])
            self.assertEqual(self.request("/api/state")["waypoints"], poses)
            reply = self.request("/api/control", dict(op="go", run="current", revision=1, sent_ms=time.time()*1000))
            self.assertTrue(reply["watch"])
            self.assertEqual(json.loads(worker.stdin.write.call_args.args[0]), {"op": "go"})

    def test_manual_takeover_is_local_and_versioned(self):
        with TemporaryDirectory() as folder:
            m = MissionRunner(Path(folder))
            m.worker = Mock()
            m.frame = dict(phase="running", speed=0., yaw_rate=0.)
            m.run, m.watch = "current", "old"
            req = dict(op="drive", vx=.48, vy=0, wz=0, down=False, gait="trot",
                       sent_ms=time.time()*1000, run="current", revision=0)
            self.assertEqual(m.request(req)[0], 409)
            m.frame.update(phase="paused", speed=.05)
            self.assertEqual(m.request(req)[0], 409)
            m.frame.update(speed=0.)
            for bad in [dict(vx=float("nan")), dict(vx=.481), dict(vx=-.481), dict(vx=0, vy=-.241),
                        dict(vx=.48, vy=.24), dict(down=True), dict(wz=.851),
                        dict(revision=False), dict(vx="0"), dict(vx=True), dict(down=0)]:
                self.assertEqual(m.request({**req, **bad})[0],409)
            m.worker.stdin.write.assert_not_called()
            self.assertEqual(m.request(req),(200,{"revision":1}))
            self.assertIsNone(m.watch)
            packet = json.loads(m.worker.stdin.write.call_args.args[0])
            self.assertEqual(packet["velocity"],[.48,0,0])
            self.assertEqual(m.request(req)[0],409)

    def test_unknown_map_and_stale_run(self):
        with TemporaryDirectory() as folder:
            m = MissionRunner(Path(folder))
            m.frame = dict(phase="ready",map=dict(w=2,h=1,x=0,y=0,res=1,cells="AP8="))
            m.worker = Mock()
            m.run = "new"
            for run,x in (("old",.5),("new",1.5),("new",float("nan"))):
                with self.assertRaises(ValueError):
                    m.action(dict(op="plan",run=run,x=x,y=.5,yaw=0))
            m.worker.stdin.write.assert_not_called()
            m.action(dict(op="plan",run="new",x=.5,y=.5,yaw=90))
            cmd=json.loads(m.worker.stdin.write.call_args.args[0])
            self.assertAlmostEqual(cmd["goal"][2],1.5707963)

    def test_stale_commands_and_motion_watchdog(self):
        with TemporaryDirectory() as folder:
            runner=MissionRunner(Path(folder))
            runner.frame={"phase":"preview"}
            runner.worker=Mock()
            runner.run="nav"
            req=dict(run="nav",revision=0,sent_ms=time.time()*1000)
            for op in ("join","handoff","acquire","release","observe"):
                self.assertEqual(runner.request(dict(req,op=op))[0],409)
            self.assertEqual(runner.request(dict(req,op="go",sent_ms=0))[0],409)
            runner.worker.stdin.write.assert_not_called()
            status, data=runner.request(dict(req,op="go"))
            self.assertEqual(status,200)
            self.assertNotIn("watch",runner.snapshot())
            self.assertEqual(runner.request(dict(req,op="go"))[0],409)
            runner.worker.stdin.write.reset_mock()
            runner.snapshot()
            runner.snapshot("wrong")
            runner.worker.stdin.write.assert_not_called()
            runner.snapshot(data["watch"])
            self.assertEqual(json.loads(runner.worker.stdin.write.call_args.args[0])["op"],"ping")
            self.assertEqual(runner.request(dict(req,revision=1,op="pause"))[0],200)
            runner.worker.stdin.write.reset_mock()
            runner.snapshot(data["watch"])
            runner.worker.stdin.write.assert_not_called()

    def test_loopback_only(self):
        app = self.serve(Console(0))
        for path, origin in (("/api/control", "https://example.org"), ("/live/enable", "")):
            self.request(path, {}, Origin=origin, expected=403)
        self.assertIsNone(app.navigation.worker)
