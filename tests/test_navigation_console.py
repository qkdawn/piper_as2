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
from lab.mission import MissionRunner, navigation_map
from lab.scenes import INDOOR
from sensors import scene_maps


def cloud_tag(work):
    raw = b"VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH 100\nHEIGHT 1\nPOINTS 100\nDATA binary\n"+bytes(1200)
    (work/"fastlio.pcd").write_bytes(raw)
    return b"# fastlio.pcd sha256="+hashlib.sha256(raw).hexdigest().encode()+b"\n"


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
            self.assertEqual(start.call_args.args[0][-2:], ["ros2_ws/run-unitree.sh", "mission"])
            runner.reader.join(5)
            self.assertEqual(runner.health()["status"], "failed")
            self.assertTrue(failed.stdin.closed and failed.stdout.closed)
            start.return_value = child = launch([sys.executable, "-c", "import sys; sys.stdin.read()"])
            try:
                runner.start(True)
                self.assertEqual(start.call_args.args[0][-3:], ["ros2_ws/run-unitree.sh", "mission", "--rebuild"])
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
            (work / "room.yaml").write_bytes(cloud_tag(work)+b"image: room.pgm\nresolution: 1\norigin: [0, 0, 0]\n")
            (work / "room.pgm").write_bytes(b"P5\n2 1\n255\n" + bytes([254, 0]))

            def seed(scene):
                digest = hashlib.sha256((work / "room.yaml").read_bytes()+(work / "room.pgm").read_bytes())
                data = dict(id=digest.hexdigest(), scene=scene, algorithm="FAST-LIO2", points=100)
                (work / "survey.json").write_text(json.dumps(data))
                (work / "seed.json").write_text(json.dumps(dict(data, localized=True)))
                return MissionRunner(work).snapshot()

            self.assertIsNone(MissionRunner(work).snapshot()["mapId"])
            offline = seed(INDOOR["version"])
            key = offline["mapId"]
            self.assertRegex(key, "[0-9a-f]{64}$")
            self.assertNotEqual(key, offline["id"])
            self.assertEqual(offline["mapFrame"], "map")
            self.assertFalse(offline["localized"])
            self.assertTrue(offline["mapSaved"])
            current = MissionRunner(work)
            current.frame.update(phase="ready")
            self.assertEqual(current.snapshot()["mapId"], key)
            current.frame.update(phase="mapping")
            self.assertIsNone(current.snapshot()["mapId"])
            self.assertIsNone(seed("b"*64)["mapId"])
            (work / "room.pgm").write_bytes(b"P5\n2 1\n255\n" + bytes([254, 205]))
            self.assertIsNone(MissionRunner(work).snapshot()["mapFrame"])
            self.assertNotEqual(seed(INDOOR["version"])["mapId"], key)
            (work / "room.pgm").write_bytes(b"P5\n2 1\n255\n" + bytes([254, 0]))
            (work / "room.yaml").write_bytes(cloud_tag(work)+b"image: room.pgm\nresolution: 1\norigin: [0, 1, 0]\n")
            self.assertNotEqual(seed(INDOOR["version"])["mapId"], key)

    def test_versioned_patrol_and_relocalization_use_current_stopped_instance(self):
        with TemporaryDirectory() as folder:
            runner = MissionRunner(Path(folder))
            runner.worker = Mock()
            runner.run = "same"
            runner.frame = dict(phase="ready", id="1"*64, sceneVersion=INDOOR["version"], localized=True,
                                speed=0., yaw_rate=0.,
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
                self.assertEqual(call(op, mapFrame=None, mapId=None), 409)
                if op != "relocalize":
                    runner.frame["localized"] = False
                    self.assertEqual(call(op), 409)
                    runner.frame["localized"] = True
            for loops in (0, 9, True, 1.5, "2"):
                self.assertEqual(call("patrol", loops=loops), 409)
            runner.frame.update(phase="running")
            self.assertEqual(call("relocalize"), 409)
            runner.frame.update(phase="paused", yaw_rate=.1)
            self.assertEqual(call("relocalize"), 409)
            runner.worker.stdin.write.assert_not_called()
            runner.frame.update(yaw_rate=0., localized=False)
            self.assertEqual(call("relocalize"), 200)
            self.assertEqual(json.loads(runner.worker.stdin.write.call_args.args[0]), {"op": "relocalize"})
            self.assertEqual(runner.snapshot()["mapId"], key)
            self.assertEqual(call("patrol", loops=8), 409)
            runner.frame["localized"] = True
            runner.frame["registration"] = dict(search=dict(id=17), alternatePose=[1.,2.,.1])
            for stale in (18, True, "17", [1,2,3]):
                self.assertEqual(call("relocalize", candidate=stale), 409)
            self.assertEqual(call("relocalize", candidate=17), 200)
            self.assertEqual(json.loads(runner.worker.stdin.write.call_args.args[0]),
                             {"op": "relocalize", "candidate": 17})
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

    def test_nav2_start_forwards_in_bounds_targets_without_preview(self):
        with TemporaryDirectory() as folder:
            runner = MissionRunner(Path(folder))
            runner.worker = Mock()
            runner.run = "current"
            runner.frame = dict(phase="ready", id="a"*64, sceneVersion=INDOOR["version"], localized=True,
                                map=dict(w=4, h=1, x=0, y=0, res=1, cells="ABj/ZA=="))

            def start(**params):
                cmd = dict(op="go", planner="nav2", run=runner.run, revision=runner.revision,
                           mapId=navigation_map(runner.scene, runner.frame), mapFrame="map", sent_ms=time.time()*1000)
                return runner.request({**cmd, **params})

            unknown = dict(x=2.5, y=.5, yaw=None)
            occupied = dict(x=3.5, y=.5, yaw=90)
            for bad in (dict(x=4.), dict(mapId="stale"), dict(mapFrame="odom"), dict(planner="scan")):
                self.assertEqual(start(**{**unknown, **bad})[0], 409)
            runner.frame["localized"] = False
            self.assertEqual(start(**unknown)[0], 409)
            runner.frame["localized"] = True
            runner.worker.stdin.write.assert_not_called()
            status, result = start(**unknown)
            self.assertEqual(status, 200)
            self.assertTrue(result["watch"])
            def packet():
                return json.loads(runner.worker.stdin.write.call_args.args[0])
            self.assertEqual(packet(), dict(op="go", goal=[2.5, .5, None]))
            runner.frame["phase"] = "blocked"
            status, retry = start(waypoints=[unknown, occupied], loops=2)
            self.assertEqual(status, 200)
            self.assertNotEqual(result["watch"], retry["watch"])
            self.assertEqual(packet(), dict(op="go", waypoints=[[2.5, .5, None], [3.5, .5, math.pi/2]], loops=2))

    def test_patrol_validates_the_entire_route_before_preview(self):
        runner = self.serve(Console(0)).navigation
        runner.frame = dict(phase="ready", id="a"*64, sceneVersion=INDOOR["version"], localized=True,
                            map=dict(w=4, h=1, x=0, y=0, res=1, cells="ABj/ZA=="))
        binding = dict(mapId=navigation_map(runner.scene, runner.frame), mapFrame="map")
        runner.run, runner.watch = "current", "old"
        first = dict(x=.5, y=.5, yaw=-90)
        last = dict(x=1.5, y=.5, yaw=180)

        def patrol(points, **overrides):
            data = dict(op="patrol", waypoints=points, run="current", revision=0, sent_ms=time.time()*1000, **binding)
            data.update(overrides)
            return data

        with patch.object(runner, "worker", Mock()) as worker:
            for invalid in ([], [first], [first]*17, [first, []], [first, dict(x=1, y=.5)]):
                self.request("/api/control", patrol(invalid), expected=409)
            for bad in (dict(x=4.5), dict(y=-.1), dict(yaw=181),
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
            reply = self.request("/api/control", dict(op="go", run="current", revision=1, sent_ms=time.time()*1000, **binding))
            self.assertTrue(reply["watch"])
            self.assertEqual(json.loads(worker.stdin.write.call_args.args[0]), {"op": "go"})

    def test_simulated_modes_use_the_same_actions_and_do_not_send_move(self):
        from as2_control import MOVE_DEFAULTS, MOVE_LIMITS
        with TemporaryDirectory() as folder:
            runner = MissionRunner(Path(folder))
            runner.worker = Mock()
            runner.run = "sim"
            runner.frame.update(phase="ready", speed=0, yaw_rate=0, sport={"fsm_id": 3, "process_state": 0})

            def mode(command):
                return runner.request(dict(op="mode", command=command, run="sim",
                                           revision=runner.revision, sent_ms=time.time()*1000))[0]

            for command in ("stand-up", "forward", "gait-other", "speed-fast"):
                self.assertEqual(mode(command), 409)
            for frame in (dict(phase="running"), dict(phase="mapping"), dict(speed=.1),
                          dict(cmd=[.01, 0, 0]), dict(down=True), dict(sport=None)):
                with patch.dict(runner.frame, frame):
                    self.assertEqual(mode("speed-low"), 409)
            runner.worker.stdin.write.assert_not_called()
            for command, method, value in (("gait-walk", "SwitchGait", 0), ("gait-run", "SwitchGait", 1),
                                           ("gait-climb", "SwitchGait", 2), ("speed-low", "SpeedLevel", 0),
                                           ("speed-high", "SpeedLevel", 1)):
                self.assertEqual(mode(command), 200)
                packet = json.loads(runner.worker.stdin.write.call_args.args[0])
                self.assertEqual((packet["op"], packet["data"], packet["revision"]), (method, value, runner.revision))
                self.assertNotIn("velocity", packet)
                if method == "SpeedLevel":
                    self.assertEqual(packet["limits"], list(MOVE_LIMITS if value else MOVE_DEFAULTS))
                self.assertEqual(runner.snapshot()["sport"]["fsm_id"], 3)  # no worker feedback yet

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
            m.frame = dict(phase="ready", localized=True, id="a"*64, sceneVersion=INDOOR["version"],
                           map=dict(w=2,h=1,x=0,y=0,res=1,cells="AP8="))
            binding = dict(mapId=navigation_map(m.scene, m.frame), mapFrame="map")
            m.worker = Mock()
            m.run = "new"
            for run,x in (("old",.5),("new",2.),("new",float("nan"))):
                with self.assertRaises(ValueError):
                    m.action(dict(op="plan",run=run,x=x,y=.5,yaw=0,**binding))
            m.worker.stdin.write.assert_not_called()
            m.action(dict(op="plan",run="new",x=.5,y=.5,yaw=90,**binding))
            cmd=json.loads(m.worker.stdin.write.call_args.args[0])
            self.assertAlmostEqual(cmd["goal"][2],1.5707963)
            for yaw in (None, 0):
                m.action(dict(op="plan",run="new",x=1.5,y=.5,yaw=yaw,**binding))
                self.assertEqual(json.loads(m.worker.stdin.write.call_args.args[0])["goal"][2],yaw)

    def test_stale_commands_and_motion_watchdog(self):
        with TemporaryDirectory() as folder:
            runner=MissionRunner(Path(folder))
            runner.frame=dict(phase="preview", localized=True, id="a"*64,
                              map={"w":1}, sceneVersion=INDOOR["version"])
            runner.worker=Mock()
            runner.run="nav"
            req=dict(run="nav",revision=0,sent_ms=time.time()*1000,
                     mapId=navigation_map(runner.scene, runner.frame),mapFrame="map")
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

    def test_unmapped_is_stationary_until_drive_or_explicit_survey(self):
        with TemporaryDirectory() as folder, patch("resource_store.HOME", Path(folder)/"data"):
            runner = MissionRunner(Path(folder)/"arena")
            self.assertEqual(runner.maps(), {"scene":"arena", "items":[]})
            runner.worker = Mock()
            runner.run = "same"
            # Simulate queued frames including a previous map and an old fix.
            runner.frame.update(phase="boot", map={"w":1}, id="a"*64, localized=True, cloud=[[1, 1]])
            runner.accept(dict(phase="unmapped", speed=0., yaw_rate=0., pose=[2., 1., 0.]))
            frame = runner.snapshot()
            self.assertIsNone(frame["mapId"])
            self.assertFalse(frame["localized"])
            self.assertFalse({"map", "id", "cloud"} & frame.keys())

            def call(op, **params):
                return runner.request(dict(op=op, run=runner.run, revision=runner.revision,
                                           sent_ms=time.time()*1000, **params))[0]

            for op in ("go", "plan", "patrol", "resume", "relocalize", "save_map", "store_map"):
                self.assertEqual(call(op), 409)
            runner.worker.stdin.write.assert_not_called()
            move = dict(vx=.2, vy=0., wz=0., gait="walk", down=False)
            self.assertEqual(call("drive", **move), 200)
            runner.frame.update(speed=.2)
            self.assertEqual(call("drive", **move), 200)
            self.assertEqual(call("rebuild"), 409)
            self.assertEqual(call("pause"), 200)
            runner.frame.update(speed=0.)
            self.assertEqual(call("survey"), 200)
            runner.accept(dict(phase="unmapped", note=""))
            self.assertEqual(runner.snapshot()["phase"], "boot")
            self.assertEqual(call("drive", **move), 409)
            runner.accept(dict(phase="unmapped", switchRejected=True, note="正在停车"))
            self.assertEqual(runner.snapshot()["phase"], "unmapped")
            self.assertEqual(call("survey"), 200)
            runner.accept(dict(phase="mapping", manualMapping=True))
            self.assertEqual(call("save_map"), 409)
            runner.frame.update(map={"w":1})
            self.assertEqual(call("save_map"), 200)
            runner.accept(dict(phase="ready", speed=0., yaw_rate=0.))
            self.assertEqual(call("rebuild"), 200)
            runner.accept(dict(phase="mapping", autoSurvey=True, map={"w":1}))
            self.assertEqual(call("save_map"), 200)
            runner.frame.update(saving=True)
            self.assertEqual(call("save_map"), 409)
            self.assertEqual([json.loads(c.args[0])["op"] for c in runner.worker.stdin.write.call_args_list],
                             ["drive", "drive", "pause", "survey", "survey", "save_map", "rebuild", "save_map"])
            self.assertEqual(runner.run, "same")

    def test_trace_graph_preserves_turns_and_keeps_unrelated_sessions_separate(self):
        from lab.road_network import build
        sessions = [[[0,0], [.5,.02], [1,0], [1,1]], [[3,0], [4,0]]]
        graph = build(sessions, "survey")
        self.assertEqual((graph["nodes"], graph["roads"], graph["revisits"]), (5,3,0))
        edges = {(p["startid"],p["endid"]) for p in (f["properties"] for f in graph["features"])
                 if "startid" in p}
        self.assertEqual(edges, {(1,2),(2,1),(2,3),(3,2),(4,5),(5,4)})
        crossing = build([[[0,0], [1,0], [1,1], [0,.02], [-1,0]]], "survey")
        self.assertEqual(crossing["revisits"], 1)

    @patch("lab.road_network._pool.submit")
    def test_scene_map_save_history_without_starting_or_moving_the_base(self, submit):
        submit.return_value.done.return_value = False
        with TemporaryDirectory() as folder, patch.object(scene_maps, "WORK", Path(folder)), \
                patch.object(resource_store, "HOME", Path(folder)/"resources"):
            work = Path(folder)/"arena"
            work.mkdir()
            runner = self.serve(Console(0)).navigation
            runner.indoor = work
            runner.select("arena")

            def write_grid(value):
                cfg = cloud_tag(work)+(b"image: room.pgm\nresolution: 1\norigin: [0,0,0]\n"
                       b"mode: trinary\nnegate: 0\nfree_thresh: 0.25\n")
                pgm = b"P5\n2 2\n255\n"+bytes([0, 254, 205, value])
                raw_id = hashlib.sha256(cfg+pgm).hexdigest()
                survey = dict(id=raw_id, scene=INDOOR["version"], draft=True, algorithm="FAST-LIO2", points=100)
                (work/"room.yaml").write_bytes(cfg)
                (work/"room.pgm").write_bytes(pgm)
                (work/"survey.json").write_text(json.dumps(survey))
                (work/"trace.json").write_text(json.dumps(dict(map=raw_id, frame="map", sessions=[[[0,0],[1,1]]])))
                runner.load()
                return self.request("/api/state")["mapId"]

            def command(op, key, expected=200, **args):
                data = dict(op=op, run=runner.run, revision=runner.revision,
                            sent_ms=time.time()*1000, mapId=key, mapFrame="map")
                return self.request("/api/control", {**data, **args}, expected=expected)

            self.assertEqual(self.request("/api/scene-maps")["items"], [])
            key = write_grid(254)
            self.assertFalse(self.request("/api/state")["mapSaved"])
            self.assertEqual(list(scene_maps.records([INDOOR])), [])
            for bad in (" ", 11, "x"*51, "a\nb"):
                command("store_map", key, 409, name=bad)
            command("store_map", "c"*64, 409, name="stale")
            self.assertEqual(command("store_map", key, name=" 西巷 ")["name"], "西巷")
            submit.assert_called_once()
            item = next(runner._versions(key))
            graph = dict(map=item.survey["id"], source="survey", nodes=2, roads=1, revisits=0, features=[
                dict(properties=dict(startid=0, endid=1), geometry=dict(coordinates=[[[0,0],[1,1]]]))])
            (item.folder/"network.geojson").write_text(json.dumps(graph))
            self.assertEqual(runner.map_data(key, False)["roads"], [[[0,0],[1,1]]])
            command("load_map", key, network=True)
            self.assertTrue(runner.frame["networkActive"])
            self.assertEqual(json.loads((work/"active-network.geojson").read_bytes()), graph)
            command("load_map", key)
            self.assertFalse((work/"active-network.geojson").exists())
            original = (work/"room.pgm").read_bytes()
            runner.load()
            self.assertEqual(self.request("/api/state")["mapName"], "西巷")
            self.assertTrue(self.request("/api/state")["mapSaved"])
            # The same version is represented only once even when both copies exist.
            records = list(scene_maps.records([INDOOR], "slam-"+key))
            self.assertEqual(len(records), 1)
            meta, preview, files = records[0]
            self.assertEqual((meta["name"], meta["version"], files["room.pgm"]), ("西巷", key, original))
            self.assertEqual(preview["pixels"], [127, 254, 0, 254])
            second = write_grid(0)
            command("store_map", second, name="东巷")
            choices = self.request("/api/scene-maps")["items"]
            self.assertEqual([(m["name"], m["current"]) for m in choices], [("东巷", True), ("西巷", False)])
            self.assertTrue(all((m["algorithm"], m["resolution"]) == ("FAST-LIO2", 1) for m in choices))
            command("load_map", key, 409, mapFrame="odom")
            command("load_map", "../arena", 409)
            command("load_map", key)
            self.assertEqual((work/"room.pgm").read_bytes(), original)
            loaded = self.request("/api/state")
            self.assertEqual(loaded["mapId"], key)
            self.assertFalse(loaded["active"] or loaded["localized"])
            with patch("lab.mission.launch") as start:
                start.return_value = launch([sys.executable, "-c", "import sys; sys.stdin.read()"])
                isolated = MissionRunner(work)
                try:
                    isolated.start(False, no_prior=True)
                    self.assertEqual(start.call_args.args[0][-1], "--no-prior")
                    self.assertNotIn("--rebuild", start.call_args.args[0])
                    self.assertNotIn("map", isolated.snapshot())
                finally:
                    isolated.close()
            with patch.object(runner, "worker", Mock()) as proc:
                runner.accept(dict(phase="unmapped", speed=.2, yaw_rate=0.))
                command("load_map", second, 409)
                runner.frame.update(speed=0.)
                command("load_map", second)
                self.assertEqual(self.request("/api/state")["phase"], "boot")
                self.assertEqual(proc.stdin.write.call_count, 1)
                digest = json.loads((work/"survey.json").read_text())["id"]
                self.assertEqual(json.loads(proc.stdin.write.call_args.args[0]), dict(op="load_map", id=digest))
                runner.accept(dict(phase="unmapped", switchRejected=True, note="未停稳"))
                self.assertEqual(self.request("/api/state")["phase"], "unmapped")
                command("load_map", second)
                runner.accept(dict(phase="localizing", id=digest, sceneVersion=INDOOR["version"]))
                self.assertIsNone(self.request("/api/state")["mapId"])
            # Only archives tied to the installed physical scene remain selectable.
            runner.scene = dict(INDOOR, version="f"*64)
            self.assertEqual(self.request("/api/scene-maps")["items"], [])
            command("load_map", key, 409)
            self.assertFalse(next(scene_maps.records([runner.scene], "slam-"+key))[0]["plannable"])

    def test_loopback_only(self):
        app = self.serve(Console(0))
        for path, origin in (("/api/control", "https://example.org"), ("/live/enable", "")):
            self.request(path, {}, Origin=origin, expected=403)
        self.assertIsNone(app.navigation.worker)
