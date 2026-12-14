import json
from unittest.mock import AsyncMock, Mock, patch

from dashboard_case import DashboardCase
from as2_live import LEASE, LOWSTATE_MAX_AGE, MAX_AGE
from unitree_webrtc_sdk.core.runtime import background_loop


class SessionTests(DashboardCase):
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
