"""WebRTC-to-native-action roundtrip without network or robot control."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"web"))
from navigation_live import NavigationSession
spec = importlib.util.spec_from_file_location("nav_onboard", ROOT/"onboard/navigation.py")
nav = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nav)


class Transport:
    free_heading = True
    def __init__(self):
        self.goals = []
        self.finish = None
    def pose(self): return [.2, .3, .4]
    def ready(self): return True
    def start(self, pose, accepted, finished, feedback):
        self.goals.append(pose)
        self.finish = finished
        accepted(object())
    def cancel(self, handle, callback):
        callback(True)
        self.finish(5, 0, "")


class Connection:
    is_connected = True
    def subscribe(self, topic, callback):
        self.callback = callback
        return lambda: None
    def publish(self, topic, text):
        self.adapter.command(text)


class Roundtrip(unittest.TestCase):
    def test_pending_survives_status_reads_until_ack_or_new_epoch(self):
        conn = Connection()
        client = NavigationSession(conn)
        conn.publish = lambda topic, text: None
        def report(epoch, ack=None):
            conn.callback({"data":"AS2NAV "+json.dumps(dict(epoch=epoch, ack=ack))})
        report("first")
        first = client.action({"op":"pause"})["pending"]
        self.assertEqual(client.action({"op":"status"})["pending"], first)
        last = client.action({"op":"stop"})["pending"]
        report("first", first)
        self.assertEqual(client.snapshot()["pending"], last)
        report("first", last)
        self.assertNotIn("pending", client.snapshot())
        client.action({"op":"pause"})
        report("second")
        self.assertNotIn("pending", client.snapshot())

    def test_stations_pause_resume_and_real_start_return(self):
        conn = Connection()
        client = NavigationSession(conn)
        transport = Transport()
        conn.adapter = nav.Patrol(transport,
            lambda text: conn.callback({"data": {"data": text}}), lambda: "map-one")
        self.assertTrue(client.action({"op":"status"})["available"])
        reply = client.action({"op":"start", "mapId":"map-one",
            "waypoints":[[1., 2., None], [3., 4., 0.]], "returnPose":[99.,99.,99.]})
        self.assertEqual(reply["ack"], reply["pending"])
        self.assertEqual(transport.goals[-1], [1., 2., None])
        self.assertEqual(client.action({"op":"pause"})["phase"], "paused")
        self.assertEqual(client.action({"op":"resume"})["phase"], "running")
        transport.finish(4, 0, "")
        self.assertEqual(transport.goals[-1], [3.,4.,0.])
        transport.finish(4, 0, "")
        self.assertEqual(transport.goals[-1], [.2,.3,.4])
        transport.finish(4, 0, "")
        self.assertEqual(client.snapshot()["completed"], 3)
        self.assertEqual(client.snapshot()["phase"], "arrived")
        self.assertEqual(client.action({"op":"stop"})["phase"], "stopped")

    def test_unavailable_bridge_and_wrong_map_do_not_submit(self):
        conn = Connection()
        client = NavigationSession(conn)
        with self.assertRaises(ValueError):
            client.action({"op":"start"})
        transport = Transport()
        conn.adapter = nav.Patrol(transport,
            lambda text: conn.callback({"data":text}), lambda: "map-one")
        client.action({"op":"status"})
        reply = client.action({"op":"start","mapId":"wrong","waypoints":[[1.,2.,0.]]})
        self.assertIn("地图",reply["error"])
        self.assertFalse(transport.goals)
        conn.is_connected = False
        self.assertFalse(client.snapshot()["available"])

from tests.as2_fixture import LoopbackCase, isolated_dashboard


class HttpNavigation(LoopbackCase):
    def test_http_loop_count_reaches_executor(self):
        app = self.serve(isolated_dashboard())
        conn = Connection()
        client = NavigationSession(conn)
        transport = Transport()
        conn.adapter = nav.Patrol(transport,lambda text:conn.callback({'data':text}),lambda:'map-one')
        app.session.navigation_action = client.action
        self.request('/api/navigation/state')
        reply = self.request('/api/navigation/control',dict(op='start',mapId='map-one',
            waypoints=[[1.,2.,None],[3.,4.,0.]],loops=2))
        self.assertEqual(len(reply['waypoints']),4)
        for _ in range(4): transport.finish(4,0,'')
        self.assertEqual(transport.goals,[[1.,2.,None],[3.,4.,0.],[1.,2.,None],[3.,4.,0.]])
        self.assertEqual(client.snapshot()['completed'],4)
        for count in (0,-1,True,1.5):
            self.request('/api/navigation/control',dict(op='start',mapId='map-one',
                waypoints=[[1.,2.,0.]],loops=count),expected=400)

    def test_browser_payload_reaches_native_station_transport(self):
        app = self.serve(isolated_dashboard())
        conn = Connection()
        client = NavigationSession(conn)
        transport = Transport()
        conn.adapter = nav.Patrol(transport,
            lambda text: conn.callback({"data":text}), lambda: "map-one")
        app.session.navigation_action = client.action
        self.assertTrue(self.request("/api/navigation/state")["available"])
        reply = self.request("/api/navigation/control", {
            "op":"start", "mapId":"map-one", "waypoints":[[1.,2.,None]]})
        self.assertEqual(reply["phase"], "running")
        self.assertEqual(transport.goals, [[1.,2.,None]])
        self.request("/api/navigation/control", {"op":"stop"})
        self.assertEqual(client.snapshot()["phase"], "stopped")
        self.request("/api/navigation/control", {"op":"unknown"}, expected=400)


class ManualOwnership(LoopbackCase):
    def test_manual_enable_pauses_navigation_and_owned_control_blocks_resume(self):
        from time import time
        from unittest.mock import Mock
        from tests.as2_fixture import FakeAS2
        from as2_live import LiveControl
        app = self.serve(isolated_dashboard())
        device = FakeAS2(threaded=False)
        control = LiveControl(device, Mock(**{'Move.return_value':0,'Euler.return_value':0}))
        control.stop_client = Mock(**{'StopMove.return_value':0})
        app.session.control, app.session.conn = control, device
        self.addCleanup(control.close)
        device.callbacks['rt/lf/sportmodestate']({'data':{'mode':3,'progress':0,'error_code':0}})
        connection = Connection()
        client = NavigationSession(connection)
        transport = Transport()
        connection.adapter = nav.Patrol(transport, lambda text:connection.callback({'data':text}), lambda:'map-one')
        app.session.navigation = client
        headers = {'X-AS2-Time':str(round(time()*1000))}
        self.request('/api/navigation/state')
        self.request('/api/navigation/control',{'op':'start','mapId':'map-one','waypoints':[[1.,2.,0.]]})
        self.request('/live/enable',{},expected=409,**headers)
        self.assertEqual(client.snapshot()['phase'],'paused')
        reply = self.request('/live/enable',{},**headers)
        self.assertTrue(reply['lease'])
        goals = len(transport.goals)
        self.request('/api/navigation/control',{'op':'resume'},expected=409)
        self.assertEqual(len(transport.goals),goals)
        self.assertEqual(client.snapshot()['phase'],'paused')
