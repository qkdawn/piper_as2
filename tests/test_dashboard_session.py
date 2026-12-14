import json
import time
from unittest.mock import AsyncMock, Mock, patch

from dashboard_case import DashboardCase
from as2_live import LEASE, LOWSTATE_MAX_AGE, MAX_AGE
from unitree_webrtc_sdk.core.runtime import background_loop


class SessionTests(DashboardCase):
    def test_no_implicit_authority_or_replay(self):
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.frame()
        self.assertEqual(self.http("/live/enable", {"seat_only": "false"})[0], 400)
        self.assertEqual(self.http("/live/enable", {}, Origin="http://other")[0], 403)
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.enable()
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-down", {}, **{"X-AS2-Time": "1"})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-down", {}, **{"X-AS2-Lease": "wrong"})[0], 403)
        self.assertEqual(self.http("/live/api/command/front-flip", {})[0], 404)
        self.http("/live/disable", {})
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.assertFalse(self.sport.mock_calls)

    def test_zenoh_diagnostics_are_independent_and_expire_without_replaying(self):
        control = self.control
        self.low_callback({"data": {"motor_state": [{"q": 0}]}})
        pkt = dict(robot=self.conn.ip, age_ms=25, frames=38, tick=801,
                   angles=[.1] * 12, imu={"quaternion": [1, 0, 0, 0], "rpy": [0, 0, 0]})
        for bad in ({}, dict(pkt, age_ms=4000), dict(pkt, robot="192.168.1.10"),
                    dict(pkt, imu={}), dict(pkt, angles=[None]*12)):
            control.receive_bridge_low(time.monotonic(), bad)
        self.assertEqual(control.snapshot()["lowstate"]["source"], "webrtc")
        control.receive_bridge_low(time.monotonic(), pkt)
        before = control.dds_low
        control.receive_bridge_low(time.monotonic(), dict(pkt, frames=52))
        self.assertEqual(before, control.dds_low)
        control._sample_link(time.monotonic())
        self.assertTrue(control.low_paused)
        low = self.http("/live/status", {})[1]["lowstate"]
        self.assertEqual((low["source"], low["frames"], low["joint_positions"]), ("zenoh", 38, 12))
        self.assertEqual(low["joints_rad"], pkt["angles"])
        self.assertFalse(low["paused"])
        self.assertGreaterEqual(low["age_ms"], 25)
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.frame()
        control.dds_low = (before[0]-4, *before[1:])
        control.low_retry_at = 0
        control._sample_link(time.monotonic())
        self.assertFalse(control.low_paused)
        self.assertFalse(control.snapshot()["lowstate"]["fresh"])
        self.bind_callbacks()
        self.low_callback({"data": {"motor_state": [{"q": 0}]}})
        self.assertEqual(control.snapshot()["lowstate"]["source"], "webrtc")
        self.assertFalse(self.sport.mock_calls)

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
        self.assertEqual(data["lowstate"]["joints_rad"], [m["q"] for m in packet["data"]["motor_state"][:12]])
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        with self.control.guard:
            self.control.low_received -= LOWSTATE_MAX_AGE + .1
        self.enable()
        stale = self.http("/live/status", {})[1]["lowstate"]
        self.assertEqual(stale["frames"], 1)
        self.assertFalse(stale["fresh"])
        self.assertIsNone(stale["rpy_deg"])
        self.assertIsNone(stale["joint_positions"])
        self.assertIsNone(stale["joints_rad"])
        with self.control.guard:
            self.control.received -= MAX_AGE + .1
        self.low_callback(packet)
        data = self.http("/live/status", {})[1]
        self.assertEqual(data["sport_frames"], 1)
        self.assertEqual(data["lowstate"]["frames"], 2)
        self.assertFalse(data["armed"])
        self.assertFalse(self.sport.mock_calls)

    def test_weak_link_suspends_diagnostics_and_only_resumes_when_stable_and_locked(self):
        control = self.control
        self.enable()
        self.low_callback({"data": {"motor_state": [{"q": 0}]}})
        with patch.object(control.low_sub, "Close", wraps=control.low_sub.Close) as pause, \
             patch.object(control.sub, "Close") as sport_close:
            for i in range(2):
                control.preview_budget.last_sport = time.monotonic() - 1
                self.frame()
                control._sample_link(time.monotonic())
                self.assertEqual(control.low_paused, bool(i))
            control._sample_link(time.monotonic())
            pause.assert_called_once()
            sport_close.assert_not_called()
        self.low_callback({"data": {"motor_state": [{"q": 1}]}})
        status = control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.assertTrue(status["lowstate"]["paused"])
        self.assertEqual(status["lowstate"]["frames"], 1)
        self.assertIsNone(status["lowstate"]["joint_positions"])
        self.assertIn("forward", status["allowed"])
        now = time.monotonic()
        control.low_retry_at = 0
        control.preview_budget.reduced_until = now - 1
        control.preview_budget.last_recovery = now - 91
        control._sample_link(now)
        self.assertTrue(control.low_paused)
        control.disable(self.lease)
        control._sample_link(now)
        self.assertFalse(control.low_paused)
        self.assertFalse(control.snapshot()["lowstate"]["fresh"])
        self.bind_callbacks()
        self.low_callback({"data": {"motor_state": [{"q": 1}]}})
        self.assertEqual(control.snapshot()["lowstate"]["joint_positions"], 1)
        self.assertEqual(self.conn.subscribe.call_count, 3)
        self.assertFalse(self.sport.mock_calls)

    def test_lowstate_counts_only_numeric_joint_fields_and_filters_zero_quaternion(self):
        self.low_callback({"data": {"imu_state": {"rpy": [0]*3, "quaternion": [0]*4},
                                    "motor_state": [{"q": 0}, {"q": False}, {}, {"q": float("nan")}]}})
        low = self.http("/live/status", {})[1]["lowstate"]
        self.assertEqual(low["joint_positions"], 1)
        self.assertIsNone(low["rpy_deg"])
        self.app.session.close()
        self.assertEqual(self.conn.subscribe.return_value.call_count, 2)

    def test_zero_sensor_frame_retains_fsm_and_pauses_without_releasing_owner(self):
        self.enable()
        packet = dict(mode=0, progress=0, stamp=dict(sec=0, nanosec=0),
                      imu_state=dict(rpy=[0, 0, 0], quaternion=[0, 0, 0, 0], accelerometer=[0, 0, 0]))
        self.callback({"data": packet})
        data = self.http("/live/status", {})[1]
        self.assertFalse(data["armed"])
        self.assertEqual(data["state"]["fsm_id"], 0)
        self.assertIsNone(data["state"]["rpy_deg"])
        self.assertIn("全为零", data["warning"])
        self.assertTrue(data["paused"])
        self.assertEqual(data["input_reason"], "invalid")
        self.assertEqual(self.http("/live/api/command/recovery-stand", {}, **{"X-AS2-Input-Epoch":"1"})[0], 403)
        self.assertNotIn("recovery-stand", data["allowed"])
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        packet["stamp"]["sec"] = 1
        packet["imu_state"]["quaternion"][0] = 1
        packet["imu_state"]["accelerometer"][2] = 9.81
        self.callback({"data": packet})
        normal = self.http("/live/status", {})[1]
        self.assertTrue(normal["armed"])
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
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 403)
        self.assertTrue(self.http("/live/status", {})[1]["armed"])
        self.conn.is_connected = False
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.conn.is_connected = True
        self.frame()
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

    @patch("as2_live.monotonic")
    def test_sport_frame_timeout_boundary(self, clock):
        clock.return_value = 0.0
        self.enable()
        for age in (.501, .600, .650):
            clock.return_value = age
            state = self.control.snapshot(self.lease)
            self.assertTrue(state["armed"])
            self.assertFalse(state["paused"])
            self.assertEqual(state["input_epoch"], 0)
        clock.return_value = .651
        state = self.control.snapshot(self.lease)
        self.assertTrue(state["paused"])
        self.assertNotIn("forward", state["allowed"])
        self.assertEqual(state["input_epoch"], 1)
        self.assertFalse(self.sport.mock_calls)

    @patch("as2_live.service_summary", return_value="ai_sport 运行中")
    def test_attitude_from_http_through_real_sdk_serialization(self, summary):
        self.app.session.close()
        self.conn.loop = background_loop()
        self.conn.next_request_id.return_value = 42
        self.conn.request = AsyncMock(return_value={"data": {"header": {
            "identity": {"id": 42, "api_id": 1007}, "status": {"code": 0}}}})
        with patch("webrtc_server.check_signaling"), patch("webrtc_server.RobotConnection",
                return_value=self.conn), patch("webrtc_server.VideoClient"), \
                patch("as2_live.SportClient") as diagnostic:
            diagnostic.return_value.GetState.return_value = (3104, None)
            status, _ = self.http("/connect", {"target": self.conn.ip, "key": "f"*32})
            self.assertEqual(status, 200)
            self.bind_callbacks()
            self.enable()
            self.conn.request.assert_not_called()
            status, result = self.http("/live/attitude", {"pitch": -2, "yaw": 5})
            self.assertEqual(status, 200, result)
            self.assertFalse(result["confirmed"])
            self.conn.request.assert_awaited_once()
            topic, packet, timeout = self.conn.request.await_args.args
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1007)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": -.02, "z": .05})
            self.assertAlmostEqual(timeout, MAX_AGE)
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
            self.stop.StopMove.assert_not_called()
