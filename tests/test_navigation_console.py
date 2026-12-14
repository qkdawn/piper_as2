import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from tests.as2_fixture import LoopbackCase
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"web"))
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

    def test_early_exit_releases_pipes_and_allows_manual_restart(self):
        with TemporaryDirectory() as folder, patch("lab.mission.launch") as start:
            runner = MissionRunner(Path(folder))
            start.return_value = failed = launch([sys.executable, "-c", "exit(1)"])
            runner.start(False)
            runner.reader.join(5)
            self.assertEqual(runner.health()["status"], "failed")
            self.assertTrue(failed.stdin.closed and failed.stdout.closed)
            start.return_value = child = launch([sys.executable, "-c", "import sys; sys.stdin.read()"])
            try:
                runner.start(False)
                self.assertTrue(runner.health()["running"])
                with self.assertRaises(ValueError):
                    runner.start(False)
            finally:
                runner.close()
            self.assertIsNotNone(child.poll())
            self.assertIsNone(runner.worker)
            with self.assertRaises(ValueError):
                runner.start(False)

    def test_navigation_page_has_no_manual_lease_panel(self):
        self.serve(Console(0))
        html = self.request("/").decode()
        for name in ("go", "plan", "replay", "map", "space"):
            self.assertIn(f'id="{name}"', html)
        for name in ("lease", "owner", "handoff", "identity", "acquire", "release", "other"):
            self.assertNotIn(f'id="{name}"', html)
        self.assertNotIn("合成地图", html)
        self.assertIsNone(self.app.navigation.worker)

    def test_manual_takeover_is_local_and_versioned(self):
        with TemporaryDirectory() as folder:
            m = MissionRunner(Path(folder))
            m.worker = Mock()
            m.frame = dict(phase="running")
            m.run, m.watch = "current", "old"
            req = dict(op="drive", vx=.5, vy=0, wz=0, down=False, gait="trot",
                       sent_ms=time.time()*1000, run="current", revision=0)
            for bad in [dict(vx=float("nan")), dict(vx=1, vy=1), dict(down=True), dict(wz=3),
                        dict(revision=False), dict(vx="0"), dict(vx=True), dict(down=0)]:
                self.assertEqual(m.request({**req, **bad})[0],409)
            m.worker.stdin.write.assert_not_called()
            self.assertEqual(m.request(req),(200,{"revision":1}))
            self.assertIsNone(m.watch)
            packet = json.loads(m.worker.stdin.write.call_args.args[0])
            self.assertEqual(packet["velocity"],[.5,0,0])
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
        self.serve(Console(0))
        self.request("/api/control", b"", Origin="https://example.org", expected=403)
        self.request("/live/enable", b"", Origin="", expected=403)
        self.assertIsNone(self.app.navigation.worker)
