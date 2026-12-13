import json
import sys
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"web"))
from navigation import Console
from lab.mission import MissionRunner, NavigationLab


class NavigationTests(unittest.TestCase):
    def test_navigation_page_has_no_manual_lease_panel(self):
        with Console(0) as server:
            Thread(target=server.serve_forever,daemon=True).start()
            try:
                client = HTTPConnection("127.0.0.1",server.server_port)
                client.request("GET","/")
                response = client.getresponse()
                self.assertEqual(response.status,200)
                html = response.read().decode()
                for name in ("go","plan","replay","map","space"):
                    self.assertIn(f'id="{name}"',html)
                for name in ("lease","owner","handoff","identity","acquire","release","other"):
                    self.assertNotIn(f'id="{name}"',html)
                self.assertNotIn("合成地图",html)
                self.assertIsNone(server.lab.owner)
                self.assertIsNone(server.lab.mission.worker)
                client.close()
            finally:
                server.shutdown()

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

    def test_authority_expiry_pauses_controller(self):
        with TemporaryDirectory() as folder:
            runner=Mock()
            lab=NavigationLab(Path(folder)/"test.json",runner)
            a,b=[lab.request(dict(op="join",name=n))[1] for n in ("a","b")]
            _,s=lab.request(dict(op="acquire",generation=0,token=a["token"]))
            runner.reset_mock()
            req=dict(op="launch",version=s["version"],generation=1,sent_ms=time.time()*1000,seq=1)
            self.assertEqual(lab.request(dict(req,token=b["token"]))[0],409)
            self.assertEqual(lab.request(dict(req,token=a["token"]))[0],200)
            runner.action.assert_called_once()
            lab.until=0
            self.assertIsNone(lab.request()[1]["owner"])
            runner.pause.assert_called_once()
            self.assertEqual(lab.request(dict(req,token=a["token"]))[0],409)
            lab.close()

    def test_loopback_only(self):
        with Console(0) as app:
            Thread(target=app.serve_forever,daemon=True).start()
            try:
                for path,origin in (("/api/control","https://example.org"),("/live/enable","")):
                    c=HTTPConnection("127.0.0.1",app.server_port)
                    c.request("POST",path,headers={"Origin":origin})
                    self.assertEqual(c.getresponse().status,403)
                    c.close()
                self.assertIsNone(app.lab.mission.worker)
            finally:
                app.shutdown()
