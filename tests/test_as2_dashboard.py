"""End-to-end loopback tests with fake WebRTC transport, no robot connection."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from threading import Thread
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from dashboard import make_server
    from as2_live import LEASE, LOWSTATE_MAX_AGE, MAX_AGE, LiveControl
    from unitree_webrtc_sdk.core.runtime import background_loop
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_connect", "unitree_webrtc_sdk"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.app = make_server(0, "192.168.1.96", "192.168.1.89")
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.control.close)
        self.addCleanup(self.app.session.close)
        self.port = self.app.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        self.conn = Mock(ip="192.168.1.96", is_connected=True)
        self.sport = Mock()
        self.sport.Move.return_value = self.sport.StopMove.return_value = 0
        self.control = LiveControl(self.conn, self.sport)
        self.app.session.control = self.control
        self.bind_callbacks()
        Thread(target=self.app.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.app.shutdown)
        self.lease = ""

    def bind_callbacks(self):
        callbacks = dict(call.args for call in self.conn.subscribe.call_args_list)
        self.callback = callbacks["rt/lf/sportmodestate"]
        self.low_callback = callbacks["rt/lf/lowstate"]

    def frame(self, mode=3, progress=0, error=0):
        self.callback({"data": {"mode": mode, "progress": progress, "error_code": error}})

    def http(self, path, data=None, **extra):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {"Origin": self.origin, "Content-Type": "application/json",
                   "X-AS2-Lease": self.lease, "X-AS2-Time": str(round(time.time()*1000)), **extra}
        conn.request("GET" if data is None else "POST", path,
                     None if data is None else json.dumps(data), headers)
        response = conn.getresponse()
        result = response.read()
        conn.close()
        if response.getheader("Content-Type", "").startswith("application/json"):
            result = json.loads(result)
        return response.status, result

    def enable(self, position=False):
        self.frame()
        code, data = self.http("/live/enable", {"position": position})
        self.assertEqual(code, 200)
        self.lease = data["lease"]

    def test_pages_and_strict_simulation_separation(self):
        for path in ["/", "/real", "/live.js", "/dashboard.css", "/camera", "/pointcloud",
                     "/pointcloud/viewer", "/assets/as2.js", "/viewer.js", "/cloud"]:
            self.assertEqual(self.http(path)[0], 200, path)
        self.assertNotIn(b'id="live"', self.http("/")[1])
        self.assertIn(b'id="live"', self.http("/real")[1])
        self.enable()
        self.assertEqual(self.http("/api/command/stand-up", {})[0], 200)
        self.assertEqual(self.http("/api/status")[1]["state"]["fsm_id"], 2)
        self.assertEqual(self.http("/live/status", {})[1]["state"]["fsm_id"], 3)
        self.assertFalse(self.sport.mock_calls)

    def test_overview_and_navigation_are_read_only(self):
        from as2_platform import sensor_page
        home = self.http("/")[1].decode()
        self.assertIn('id="twin"', home)
        self.assertIn('id="recentList"', home)
        self.assertNotIn('/assets/as2.js', home)
        self.assertNotIn('/live.js', home)
        self.assertIn('id="device-controls"', self.http("/simulation")[1].decode())
        for key in ('snapshots', 'recordings', 'sensors'):
            self.assertIn(key, self.http('/api/overview')[1])
        pages = [home, sensor_page(False).decode(), sensor_page(True).decode()]
        pages.extend(self.http(url)[1].decode() for url in ('/simulation', '/real', '/pointcloud', '/camera', '/lab'))
        for html in pages:
            nav = html.split('<nav aria-label="平台导航">')[1].split('</nav>')[0]
            self.assertEqual(nav.count('aria-current="page"'), 1)
            self.assertEqual(nav.count('<a '), 8)
            for title in ('平台总览', '真机控制', '前置相机', '实时采集', '本地回放', '模拟控制', '点云示例', '导航与遥操作'):
                self.assertEqual(nav.count(title + '</a>'), 1)
            self.assertIn('?replay=latest', nav)
            self.assertNotIn('<!--TWIN-->', html)
        self.assertFalse(self.sport.mock_calls)

    def test_navigation_routes_are_isolated(self):
        for route in ("/kinematic-test", "/kinematic.js", "/api/lab", "/api/lab/nav2", "/api/lab/episode"):
            self.assertEqual(self.http(route)[0], 404)
        self.assertEqual(self.http("/api/lab", {"op":"join"})[0], 404)
        self.assertEqual(self.http("/api/control", {"op":"launch"}, Origin="http://other")[0], 403)
        self.assertEqual(self.http("/api/state")[1]["active"], False)
        self.assertFalse(self.sport.mock_calls)

    def test_no_implicit_authority_or_replay(self):
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.frame()
        self.assertEqual(self.http("/live/enable", {"position": "false"})[0], 400)
        self.assertEqual(self.http("/live/enable", {}, Origin="http://other")[0], 403)
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.enable()
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-down", {}, **{"X-AS2-Time": "1"})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-down", {}, **{"X-AS2-Lease": "wrong"})[0], 403)
        self.assertEqual(self.http("/live/api/command/body-left", {})[0], 422)
        self.assertEqual(self.http("/live/api/command/front-flip", {})[0], 404)
        self.http("/live/disable", {})
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.assertFalse(self.sport.mock_calls)

    def test_position_grant_is_scoped_and_never_walks(self):
        self.enable(position=True)
        self.sport.BodyPosition.return_value = 0
        for direction, x, y in (("forward", .03, 0), ("back", -.03, 0),
                                ("left", 0, .03), ("right", 0, -.03)):
            action = "body-" + direction
            self.assertIn(action, self.http("/live/status", {})[1]["allowed"])
            status, result = self.http("/live/api/command/" + action, {})
            self.assertEqual(status, 200)
            self.assertTrue(result["acknowledged"])
            self.assertFalse(result["confirmed"])
            self.sport.BodyPosition.assert_called_with(x, y, 0, 0)
        self.frame(1)
        self.assertEqual(self.http("/live/api/command/body-left", {})[0], 409)
        self.http("/live/disable", {})
        self.enable()
        self.assertNotIn("body-left", self.http("/live/status", {})[1]["allowed"])
        self.assertEqual(self.http("/live/api/command/body-left", {"position": True})[0], 422)
        self.assertEqual(self.sport.BodyPosition.call_count, 4)
        self.sport.Move.assert_not_called()

    def test_position_not_implemented_disables_only_position(self):
        self.enable(position=True)
        self.sport.BodyPosition.return_value = 3203
        self.assertEqual(self.http("/live/api/command/body-left", {})[0], 502)
        state = self.http("/live/status", {})[1]
        self.assertIn("3203", state["position_error"])
        self.assertTrue(state["armed"])
        self.assertIn("forward", state["allowed"])
        self.assertNotIn("body-left", state["allowed"])
        self.assertEqual(self.http("/live/api/command/body-right", {})[0], 422)
        self.http("/live/disable", {})
        self.assertEqual(self.http("/live/enable", {"position": True})[0], 422)
        self.sport.BodyPosition.assert_called_once()
        self.sport.Move.assert_not_called()

    def test_position_refusal_and_timeout(self):
        self.enable(position=True)
        path = "/live/api/command/body-forward"
        self.sport.BodyPosition.return_value = -1
        self.assertIn("-1", self.http(path, {})[1]["error"])
        self.assertTrue(self.http("/live/status", {})[1]["armed"])
        self.sport.BodyPosition.return_value = 3104
        self.assertIn("结果未知", self.http(path, {})[1]["error"])
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.assertEqual(self.http(path, {})[0], 403)
        self.assertEqual(self.sport.BodyPosition.call_count, 2)
        self.sport.Move.assert_not_called()

    def test_lowstate_has_independent_freshness_and_no_control_authority(self):
        initial = self.http("/live/status", {})[1]
        self.assertEqual(initial["lowstate"]["frames"], 0)
        self.assertIsNone(initial["lowstate"]["age_ms"])
        packet = {"data": {"imu_state": {"rpy": [0, 0, 0], "quaternion": [1, 0, 0, 0]},
                           "motor_state": [{"q": 0.1}] * 35}}
        self.low_callback(packet)
        data = self.http("/live/status", {})[1]
        self.assertEqual(data["sport_frames"], 0)
        self.assertTrue(data["lowstate"]["fresh"])
        self.assertEqual(data["lowstate"]["rpy_deg"], [0, 0, 0])
        self.assertEqual(data["lowstate"]["joint_positions"], 12)
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        with self.control.guard:
            self.control.low_received -= LOWSTATE_MAX_AGE + .1
        self.enable()
        stale = self.http("/live/status", {})[1]["lowstate"]
        self.assertEqual(stale["frames"], 1)
        self.assertFalse(stale["fresh"])
        self.assertIsNone(stale["rpy_deg"])
        self.assertIsNone(stale["joint_positions"])
        with self.control.guard:
            self.control.received -= MAX_AGE + .1
        self.low_callback(packet)
        data = self.http("/live/status", {})[1]
        self.assertEqual(data["sport_frames"], 1)
        self.assertEqual(data["lowstate"]["frames"], 2)
        self.assertFalse(data["armed"])
        self.assertFalse(self.sport.mock_calls)

    def test_lowstate_counts_only_numeric_joint_fields_and_filters_zero_quaternion(self):
        self.low_callback({"data": {"imu_state": {"rpy": [0]*3, "quaternion": [0]*4},
                                    "motor_state": [{"q": 0}, {"q": False}, {}, {"q": float("nan")}]}})
        low = self.http("/live/status", {})[1]["lowstate"]
        self.assertEqual(low["joint_positions"], 1)
        self.assertIsNone(low["rpy_deg"])
        self.app.session.close()
        self.assertEqual(self.conn.subscribe.return_value.call_count, 2)

    def test_zero_sensor_frame_retains_fsm_but_locks_control(self):
        self.enable()
        packet = dict(mode=0, progress=0, stamp=dict(sec=0, nanosec=0),
                      imu_state=dict(rpy=[0, 0, 0], quaternion=[0, 0, 0, 0], accelerometer=[0, 0, 0]))
        self.callback({"data": packet})
        data = self.http("/live/status", {})[1]
        self.assertFalse(data["armed"])
        self.assertEqual(data["state"]["fsm_id"], 0)
        self.assertIsNone(data["state"]["rpy_deg"])
        self.assertIn("全为零", data["warning"])
        self.assertNotIn("recovery-stand", data["allowed"])
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        packet["stamp"]["sec"] = 1
        packet["imu_state"]["quaternion"][0] = 1
        packet["imu_state"]["accelerometer"][2] = 9.81
        self.callback({"data": packet})
        normal = self.http("/live/status", {})[1]
        self.assertFalse(normal["armed"])
        self.assertFalse(normal["warning"])
        self.assertEqual(normal["state"]["rpy_deg"], [0, 0, 0])
        self.assertFalse(self.sport.mock_calls)

    @patch("as2_live.service_summary", return_value="ai_sport 已停止")
    def test_status_guard_and_timeout_diagnostic(self, summary):
        client = Mock()
        client.GetState.return_value = (3104, None)
        self.control.diagnose(client)
        self.assertIn("3104", self.http("/live/status", {})[1]["warning"])
        self.assertIn("ai_sport 已停止", self.http("/live/status", {})[1]["warning"])
        summary.assert_called_once_with(self.conn)
        self.frame(progress=0.3)
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.enable()
        self.frame(error=1)
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.frame()
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.enable()
        self.control.until -= LEASE
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.enable()
        self.conn.is_connected = False
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.assertFalse(self.sport.mock_calls)

    def test_state_readback_and_no_unverified_confirmation(self):
        self.enable()
        self.sport.SpeedLevel.return_value = 0
        status, result = self.http("/live/api/command/speed-low", {})
        self.assertEqual(status, 200)
        self.assertFalse(result["confirmed"])
        self.sport.StandDown.side_effect = lambda: self.frame(1) or 0
        status, result = self.http("/live/api/command/stand-down", {})
        self.assertEqual(status, 200)
        self.assertTrue(result["confirmed"])
        self.sport.StandDown.assert_called_once_with()
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 409)

    def test_jog_stops_on_stale_state(self):
        self.enable()
        path = "/live/api/jog/forward"
        token = "test-move"
        code, result = self.http(path, {"phase": "start", "token": token})
        self.assertEqual(code, 200)
        self.assertFalse(result["confirmed"])
        self.sport.Move.assert_called_once()
        with self.control.guard:
            self.control.received -= MAX_AGE
        deadline = time.monotonic() + 1
        while not self.sport.StopMove.called and time.monotonic() < deadline:
            time.sleep(.02)
        self.sport.StopMove.assert_called_once()
        self.assertEqual(self.http(path, {"phase": "renew", "token": token})[0], 403)
        self.frame()
        self.assertFalse(self.http("/live/status", {})[1]["armed"])

    def test_lock_retires_jog_and_stop_is_always_available(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.assertEqual(self.http(path, {"phase": "start", "token": "running123"})[0], 200)
        self.http("/live/disable", {})
        self.lease = ""
        self.assertEqual(self.http("/live/api/command/stop", {})[0], 200)
        self.assertTrue(self.sport.StopMove.called)
        self.assertEqual(self.http(path, {"phase": "start", "token": "running123"})[0], 403)

    @patch("as2_live.service_summary", return_value="ai_sport 运行中")
    def test_position_from_http_through_real_sdk_serialization(self, summary):
        self.app.session.close()
        self.conn.loop = background_loop()
        self.conn.next_request_id.return_value = 42
        self.conn.request = AsyncMock(return_value={"data": {"header": {
            "identity": {"id": 42, "api_id": 1009}, "status": {"code": 0}}}})
        with patch("webrtc_server.check_signaling"), patch("webrtc_server.RobotConnection",
                return_value=self.conn), patch("webrtc_server.VideoClient"), \
                patch("as2_live.SportClient") as diagnostic:
            diagnostic.return_value.GetState.return_value = (3104, None)
            status, _ = self.http("/connect", {"target": self.conn.ip, "key": "f"*32})
            self.assertEqual(status, 200)
            self.bind_callbacks()
            self.enable(position=True)
            self.conn.request.assert_not_called()
            status, result = self.http("/live/api/command/body-left", {})
            self.assertEqual(status, 200, result)
            self.assertFalse(result["confirmed"])
            self.conn.request.assert_awaited_once()
            topic, packet, timeout = self.conn.request.await_args.args
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1009)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": .03, "z": 0, "yaw": 0})
            self.assertEqual(timeout, 5)
            self.conn.publish_request_noreply.assert_not_called()

    @patch("as2_live.service_summary", return_value="ai_sport 运行中")
    def test_full_connect_without_using_a_robot(self, summary):
        self.app.session.close()
        self.assertEqual(self.http("/live/status", {})[1], {"connected": False})
        with patch("webrtc_server.check_signaling"), patch("webrtc_server.RobotConnection",
                return_value=self.conn), patch("webrtc_server.SportClient", return_value=self.sport), \
                patch("webrtc_server.VideoClient"), \
                patch("as2_live.SportClient") as diagnostic:
            diagnostic.return_value.GetState.return_value = (3104, None)
            status, response = self.http("/connect", {"target": self.conn.ip, "key": "f"*32})
            self.assertEqual(status, 200, response)
            self.assertTrue(response["connected"])
            self.assertFalse(response["armed"])
            self.assertNotIn("f"*32, str(response))
            self.assertEqual(self.http("/disconnect", {})[1], {"connected": False})
            self.sport.Move.assert_not_called()
            self.sport.StopMove.assert_not_called()
