import time

from dashboard_case import DashboardCase
from as2_live import MAX_AGE


class MotionTests(DashboardCase):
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
