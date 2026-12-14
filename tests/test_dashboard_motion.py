import json
import time
from threading import Event, Thread
from unittest.mock import Mock, patch

from dashboard_case import DashboardCase
from as2_live import LEASE, MAX_AGE


class MotionTests(DashboardCase):
    def test_delayed_move_loop_only_dispatches_latest_direction_and_drops_released_input(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        path = "/live/api/jog/forward"
        token = "delayed-loop"
        self.expect(200, path, dict(phase="start", token=token))
        for i, direction in enumerate(("left", "right", "forward+turn-left"), 1):
            reply = self.http("/live/steer", dict(token=token, revision=i, direction=direction))
            self.assertEqual(reply[0], 200, reply)
        self.sport.Move.assert_not_called()
        loop.call_soon_threadsafe.assert_called_once()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_called_once_with(.12, 0, .25)
        timing = self.control.snapshot()["timing"]
        self.assertGreaterEqual(timing["move_merged"], 3)
        self.assertIsNotNone(timing["move_wait_ms"])
        self.expect(200, "/live/steer", dict(token=token,revision=4,direction="right"))
        self.expect(200, path, dict(phase="stop",token=token))
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_called_once()
        self.stop.StopMove.assert_called_once()

    def test_move_on_actual_sdk_event_loop_does_not_replay_delayed_ticks(self):
        import asyncio
        from as2_webrtc import SportClient
        from tests.test_as2_sdk import FakeConnection

        sent, stalled, resume = Event(), Event(), Event()
        class Transport(FakeConnection):
            def publish_request_noreply(self, topic, packet):
                self.on_loop = asyncio.get_running_loop() is self.loop
                super().publish_request_noreply(topic, packet)
                sent.set()

        transport = Transport()
        control = self.control
        control._move_loop = transport.loop
        control.sport = SportClient(transport)
        control.sport.Init()
        self.enable()
        token = "event-loop-test"
        path = "/live/api/jog/forward"
        transport.loop.call_soon_threadsafe(lambda: (stalled.set(), resume.wait(2)))
        try:
            self.assertTrue(stalled.wait(1))
            self.expect(200, path, dict(phase="start", token=token))
            time.sleep(.11)
            self.expect(200, "/live/steer", dict(token=token, revision=1, direction="right"))
            self.assertFalse(sent.is_set())
        finally:
            resume.set()
        self.assertTrue(sent.wait(.3))
        self.expect(200, path, dict(phase="stop", token=token))
        self.assertTrue(transport.on_loop)
        for topic, packet in transport.sent:
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1008)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": -.08, "z": 0})
        self.assertGreaterEqual(control.snapshot()["timing"]["move_merged"], 1)

    def test_stale_sport_feedback_cancels_callback_already_in_sdk_loop(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        self.expect(200, "/live/api/jog/forward", dict(phase="start", token="delayed-start"))
        with self.control.guard:
            self.control.received -= MAX_AGE + .1
        self.frame()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_not_called()
        self.assertIsNone(self.control._current)

    def test_steer_updates_one_live_jog_without_an_intermediate_stop(self):
        self.enable()
        token = "steer-live-key"
        turned = Event()
        def move(vx, vy, yaw):
            if (vx, vy, yaw) == (0, -0.08, 0):
                turned.set()
            return 0
        self.sport.Move.side_effect = move
        self.expect(200, "/live/api/jog/forward", {"phase":"start", "token":token})
        data = dict(token=token, direction="right", revision=1)
        self.expect(200, "/live/steer", data)
        self.assertTrue(turned.wait(.3))
        self.expect(409, "/live/steer", dict(data, direction="back"))
        self.expect(409, "/live/api/jog/forward", {"phase":"renew", "token":token})
        self.expect(200, "/live/api/jog/right", {"phase":"renew", "token":token})
        self.stop.StopMove.assert_not_called()
        self.expect(200, "/live/api/jog/right", {"phase":"stop", "token":token})
        self.expect(409, "/live/steer", dict(data, revision=2))
        self.stop.StopMove.assert_called_once()
        self.sport.Move.assert_called_with(0, -0.08, 0)

    def test_speed_locked_to_token_through_renew_steer_and_stop(self):
        self.enable()
        path = "/live/api/jog/forward"
        combined = Event()
        def move(vx, vy, yaw):
            if (vx, vy, yaw) == (.30, 0, .55):
                combined.set()
            return 0
        self.sport.Move.side_effect = move
        token = "speed-normal"
        self.expect(200, path, dict(token=token, phase="start", profile="normal"))
        self.sport.Move.assert_called_with(.30, 0, 0)
        self.expect(400, path, dict(token=token, phase="renew", profile="brisk"))
        self.expect(200, path, dict(token=token, phase="renew"))
        self.expect(200, "/live/steer", dict(token=token, revision=1, direction="forward+turn-left"))
        self.assertTrue(combined.wait(.3))
        self.assertIn(self.http(path, dict(token=token, phase="stop"))[0], (200, 202))
        self.sport.SpeedLevel.assert_not_called()
        self.stop.StopMove.assert_called_once()

    def test_speed_allowlist_and_diagonal_limits(self):
        from as2_control import DRIVE_SPEEDS
        self.enable()
        path = "/live/api/jog/back+right+turn-right"
        for bad in (1, None, {}, [1, 2, 3], "turbo"):
            self.expect(400, path, dict(token="speed-brisk", phase="tap", profile=bad))
        self.sport.Move.assert_not_called()
        for name, (x, y, z) in DRIVE_SPEEDS.items():
            for vx, vy, yaw in self.control.jog_profiles[name].values():
                self.assertLessEqual((vx / x)**2 + (vy / y)**2, 1.000001)
                self.assertLessEqual(abs(yaw), z)
        self.expect(200, path, dict(token="speed-brisk", phase="tap", profile="brisk"))
        vx, vy, yaw = self.sport.Move.call_args.args
        self.assertAlmostEqual(vx, -.48 / 2**.5)
        self.assertAlmostEqual(vy, -.24 / 2**.5)
        self.assertEqual(yaw, -.85)
        self.http(path, dict(token="speed-brisk", phase="stop"))

    def test_steer_combines_forward_and_yaw_then_resumes_forward(self):
        self.enable()
        combined, straight = Event(), Event()

        def move(vx, vy, yaw):
            if (vx, vy, yaw) == (.12, 0, .25):
                combined.set()
            elif combined.is_set() and (vx, vy, yaw) == (.12, 0, 0):
                straight.set()
            return 0

        self.sport.Move.side_effect = move
        token = "combined-key"
        path = "/live/api/jog/forward"
        self.expect(200, path, dict(phase="start", token=token))
        data = dict(token=token, direction="forward+turn-left", revision=1)
        self.expect(200, "/live/steer", data)
        self.assertTrue(combined.wait(.3))
        self.expect(200, path + "+turn-left", dict(phase="renew", token=token))
        self.frame()
        self.expect(200, "/live/steer", dict(data, direction="forward", revision=2))
        self.assertTrue(straight.wait(.3))
        self.expect(409, "/live/steer", data)
        self.stop.StopMove.assert_not_called()
        self.assertIn(self.http(path, dict(phase="stop", token=token))[0], (200, 202))
        self.expect(409, "/live/steer", dict(data, revision=3))
        self.stop.StopMove.assert_called_once()

    def test_combination_whitelist_and_speed_limits(self):
        self.assertEqual(len(self.control.jogs), 26)
        for vx, vy, yaw in self.control.jogs.values():
            self.assertLessEqual((vx / .12)**2 + (vy / .08)**2, 1.000001)
            self.assertLessEqual(abs(yaw), .25)
        self.enable()
        token = "diagonal-key"
        path = "/live/api/jog/"
        for bad in ("forward+back", "left+right", "turn-left+turn-right", "left+left", "forward+sit"):
            self.expect(404, path + bad, dict(phase="start", token=token))
        self.sport.Move.assert_not_called()
        self.expect(200, path + "back+right+turn-right", dict(phase="start", token=token))
        vx, vy, yaw = self.sport.Move.call_args.args
        self.assertAlmostEqual(vx, -.12 / 2**.5)
        self.assertAlmostEqual(vy, -.08 / 2**.5)
        self.assertEqual(yaw, -.25)
        for bad in ("forward+back", "left+left", "turn-left+turn-right"):
            self.expect(409, "/live/steer", dict(token=token, direction=bad, revision=1))
        self.assertIn(self.http(path + "stop", dict(phase="stop", token=token))[0], (200, 202))

    def test_steer_rejects_foreign_expired_or_stale_input(self):
        self.enable()
        data = dict(token="validated-hold", direction="right", revision=1)
        self.expect(400, "/live/steer", {})
        self.expect(403, "/live/steer", data)
        self.expect(200, "/live/api/jog/forward", {"phase":"start","token":data["token"]})
        self.expect(403, "/live/steer", data, **{"X-AS2-Lease":"other"})
        self.expect(403, "/live/steer", data, **{"X-AS2-Input-Epoch":"9"})
        self.expect(409, "/live/steer", data, **{"X-AS2-Time":"0"})
        self.expect(409, "/live/steer", dict(data, token="other-key"))
        self.expect(409, "/live/steer", dict(data, direction="stand-up"))
        self.expect(400, "/live/steer", dict(data, revision=True))
        with self.control._motion:
            self.control._current.expires = time.monotonic() - 1
        self.expect(409, "/live/steer", data)
        self.assertTrue(all(c.args == (.12,0,0) for c in self.sport.Move.call_args_list))

    def test_jog_stops_on_stale_state(self):
        self.enable()
        path = "/live/api/jog/forward"
        token = "test-move"
        result = self.expect(200, path, {"phase": "start", "token": token})
        self.assertFalse(result["confirmed"])
        self.sport.Move.assert_called_once()
        with self.control.guard:
            self.control.received -= MAX_AGE
        deadline = time.monotonic() + 1
        while not self.stop.StopMove.called and time.monotonic() < deadline:
            time.sleep(.02)
        self.stop.StopMove.assert_called_once()
        self.expect(403, path, {"phase": "renew", "token": token})
        paused = self.http("/live/status", {})[1]
        self.assertTrue(paused["paused"])
        self.assertFalse(paused["armed"])
        self.assertNotIn("forward", paused["allowed"])
        self.expect(403, "/live/api/command/speed-low", {})
        self.expect(409, "/live/enable", {})
        self.frame()
        recovered = self.http("/live/status", {})[1]
        self.assertTrue(recovered["armed"])
        self.assertFalse(recovered["paused"])
        self.assertEqual(recovered["input_epoch"], 1)
        self.expect(403, path, {"phase":"start","token":"delayed123"})
        self.expect(403, "/live/api/command/speed-low", {})
        self.sport.SpeedLevel.assert_not_called()
        self.sport.Move.assert_called_once()
        headers = {"X-AS2-Input-Epoch":"1"}
        self.expect(409, path, {"phase":"renew","token":token}, **headers)
        self.expect(200, path, {"phase":"start","token":"newpress123"}, **headers)

    def test_preview_and_motion_recover_independently_after_feedback_gap(self):
        now = 10.0
        with patch("as2_live.monotonic", lambda: now), patch("as2_video.monotonic", lambda: now):
            self.enable()
            now += .4
            status = self.http("/live/status", {})[1]
            self.assertEqual(status["timing"]["video_fps_limit"], 5)
            self.assertTrue(status["armed"])
            now += .9
            status = self.http("/live/status", {})[1]
            self.assertEqual(status["timing"]["video_fps_limit"], 5)
            self.assertTrue(status["paused"])
            self.frame()
            status = self.http("/live/status", {})[1]
            self.assertEqual(status["timing"]["sport_gap_ms"], 1300)
            self.assertEqual(status["timing"]["video_fps_limit"], 5)
            self.assertTrue(status["armed"])
            self.assertEqual(status["input_epoch"], 1)
            self.assertFalse(self.sport.mock_calls)

    def test_heartbeat_failure_is_distinct_from_a_sport_gap(self):
        self.enable()
        self.conn.datachannel.pub_sub.connection_lost_reason = "no heartbeat response from robot for 8.0s"
        self.conn.is_connected = False
        status = self.http("/live/status", {})[1]
        self.assertFalse(status["connected"] or status["armed"] or status["paused"])
        self.assertIn("心跳超时", status["warning"])
        self.assertIsNone(self.control.owner)

    def test_gap_between_polls_cannot_restart_held_motion(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.expect(200, path, {"phase":"start","token":"held-key1"})
        with self.control.guard:
            self.control.received -= MAX_AGE + .05
        self.frame()
        deadline = time.monotonic() + 1
        while not self.stop.StopMove.called and time.monotonic() < deadline:
            time.sleep(.01)
        self.stop.StopMove.assert_called_once()
        self.sport.Move.assert_called_once()
        self.assertTrue(self.http("/live/status", {})[1]["armed"])
        self.expect(403, path, {"phase":"renew","token":"held-key1"})

    @patch("as2_live.monotonic")
    def test_long_frame_gap_keeps_polling_owner_but_invalidates_input(self, clock):
        clock.return_value = 10
        self.enable()
        for seconds in range(1, 12):
            clock.return_value = 10 + seconds
            status = self.http("/live/status", {})[1]
            self.assertTrue(status["connected"] and status["paused"])
            self.assertFalse(status["armed"])
            self.assertEqual(status["age_ms"], seconds * 1000)
            self.assertEqual(status["input_epoch"], 1)
            self.assertNotIn("forward", status["allowed"])
        until = self.control.until
        clock.return_value += .1
        other = self.http("/live/status", {}, **{"X-AS2-Lease":"other"})[1]
        self.assertFalse(other["paused"] or other["armed"])
        self.assertEqual(self.control.until, until)
        self.frame()
        self.assertTrue(self.http("/live/status", {})[1]["armed"])
        self.expect(403, "/live/api/command/speed-low", {})
        self.assertFalse(self.sport.mock_calls)

    @patch("as2_live.monotonic")
    def test_other_tab_cannot_keep_absent_owner_enabled(self, clock):
        clock.return_value = 10
        self.enable()
        for t in (10.5, 11):
            clock.return_value = t
            self.frame()  # Isolate browser silence from a robot feedback gap.
        self.control.snapshot("other")
        clock.return_value = 10 + LEASE
        self.frame()
        self.assertFalse(self.control.snapshot("other")["armed"])
        self.assertEqual(self.control.until, 0)
        self.expect(409, "/live/enable", {}, **{"X-AS2-Lease":"other"})
        clock.return_value += 60
        self.frame()
        self.expect(403, "/live/api/command/speed-low", {}, **{"X-AS2-Input-Epoch":"1"})
        resumed = self.http("/live/status", {})[1]
        self.assertTrue(resumed["armed"])
        self.assertEqual(resumed["input_epoch"], 1)
        self.assertEqual(resumed["input_reason"], "heartbeat")
        self.expect(403, "/live/api/command/speed-low", {})
        self.assertFalse(self.sport.mock_calls)

    def test_pause_retires_motion_reserves_owner_and_ignores_duplicate_pause(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.expect(200, path, {"phase":"start","token":"old-hold"})
        self.http("/live/pause", {}, **{"X-AS2-Lease":"other"})
        self.assertEqual(self.control.input_epoch, 0)
        self.http("/live/pause", {})
        self.assertIsNone(self.control._current)
        passive = self.http("/live/status", {}, **{"X-AS2-Background":"1"})[1]
        self.assertTrue(passive["paused"])
        self.assertEqual(passive["allowed"], ["stop"])
        self.assertEqual(self.control.until, 0)
        self.expect(403, path, {"phase":"start","token":"late-key"})
        deadline = time.monotonic() + 1
        while self.control._stop_required and time.monotonic() < deadline:
            time.sleep(.01)
        self.stop.StopMove.assert_called_once()
        self.frame()
        status = self.http("/live/status", {}, **{"X-AS2-Reset-Input":"1"})[1]
        self.assertTrue(status["armed"])
        self.assertEqual(status["input_epoch"], 1)
        self.expect(403, path, {"phase":"renew","token":"old-hold"})
        self.assertEqual(self.http(path, {"phase":"start","token":"new-hold"},
                                   **{"X-AS2-Input-Epoch":"1"})[0], 200)
        self.http("/live/pause", {})
        self.assertEqual(self.control._current.token, "new-hold")
        self.http("/live/disable", {})

    def test_resume_repeats_lost_blur_and_does_not_undo_explicit_lock(self):
        self.enable()
        status = self.http("/live/status", {}, **{"X-AS2-Reset-Input":"1"})[1]
        self.assertEqual(status["input_epoch"], 1)
        self.assertEqual(status["input_reason"], "focus")
        self.http("/live/pause", {}, **{"X-AS2-Input-Epoch":"1"})
        self.http("/live/disable", {})
        self.assertFalse(self.http("/live/status", {})[1]["armed"])
        self.assertFalse(self.sport.mock_calls)

    def test_lowstate_delay_and_frame_counts_do_not_gate_control(self):
        self.enable()
        with self.control.guard:
            self.control.sport_count = self.control.low_count = 1001
            self.control.low_received = time.monotonic() - 1.2
        data = self.control.snapshot(self.lease)
        self.assertGreaterEqual(data["lowstate"]["age_ms"], 1200)
        self.assertTrue(data["armed"])
        self.assertIn("forward", data["allowed"])

    def test_stop_waits_for_delayed_webrtc_reply_after_release(self):
        self.enable()
        path = "/live/api/jog/forward"
        token = "delayed-stop"
        self.expect(200, path, {"phase": "start", "token": token})

        def delayed_reply():
            pending = self.control.snapshot(self.lease)
            self.assertEqual(pending["warning"], "正在停止移动")
            self.assertEqual(pending["allowed"], ["stop"])
            self.assertIsNone(self.control._current)
            # Model an 800 ms reply using the actual timeout given to the SDK.
            return 0 if self.stop.SetTimeout.call_args.args[0] >= .8 else 3104

        self.stop.StopMove.side_effect = delayed_reply
        result = self.expect(200, path, {"phase": "stop", "token": token})
        self.assertTrue(result["acknowledged"])
        self.stop.SetTimeout.assert_called_with(1.0)
        self.stop.StopMove.assert_called_once()
        self.assertFalse(self.control.snapshot(self.lease)["warning"])

    def test_slow_stop_runs_once_in_background_without_replaying_keys(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.expect(200, path, {"phase": "start", "token": "first-key"})
        entered, release = Event(), Event()
        def delayed():
            entered.set()
            return 0 if release.wait(2) else 3104

        self.stop.StopMove.side_effect = delayed
        try:
            data = self.expect(202, path, {"phase": "stop", "token": "first-key"})
            self.assertFalse(data["acknowledged"])
            self.assertTrue(data["stop_pending"])
            self.assertTrue(entered.wait(1))
            job = self.control._stop_job
            self.expect(202, "/live/api/command/stop", {})
            self.frame()
            pending = self.http("/live/status", {})[1]
            self.assertTrue(pending["armed"] and pending["stop_pending"])
            self.assertEqual(pending["allowed"], ["stop"])
            fresh = {"X-AS2-Input-Epoch":str(pending["input_epoch"])}
            self.expect(409, path, {"phase":"start", "token":"second-key"}, **fresh)
            self.expect(409, "/live/api/command/sit", {}, **fresh)
            self.sport.Sit.assert_not_called()
            self.stop.StopMove.assert_called_once()
        finally:
            release.set()
        job.result(timeout=1)
        self.assertFalse(self.control.snapshot(self.lease)["stop_pending"])
        self.expect(409, path, {"phase":"renew", "token":"first-key"}, **fresh)
        self.sport.Move.assert_called_once()
        self.stop.StopMove.assert_called_once()

    def test_stop_bypasses_busy_sport_client(self):
        import asyncio
        from as2_webrtc import SportClient
        from tests.test_as2_sdk import FakeConnection

        entered, release = Event(), Event()
        packets = []
        class DelayedTransport(FakeConnection):
            async def request(self, topic, packet, timeout):
                identity = packet["header"]["identity"]
                packets.append((identity, timeout))
                if identity["api_id"] != 1003:
                    entered.set()
                    await asyncio.wait_for(asyncio.to_thread(release.wait, 2), 2.5)
                return await super().request(topic, packet, timeout)

        transport = DelayedTransport()
        self.control._client = SportClient(transport)
        self.control.stop_client = SportClient(transport)
        self.control._client.Init()
        self.control.stop_client.Init()
        self.enable()
        response = []
        busy = Thread(target=lambda: response.append(self.http("/live/api/command/speed-low", {})))
        busy.start()
        try:
            self.assertTrue(entered.wait(1))
            reply = self.expect(200, "/live/api/command/stop", {})
            self.assertTrue(reply["acknowledged"])
            self.assertTrue(busy.is_alive())
            self.assertEqual(len(packets), 2)
            self.assertEqual(packets[1][0]["api_id"], 1003)
            self.assertNotEqual(packets[0][0]["id"], packets[1][0]["id"])
            self.assertEqual([timeout for _, timeout in packets], [5, 1])
        finally:
            release.set()
            busy.join(3)
        self.assertEqual(response[0][0], 200)

    def test_stop_timeout_still_blocks_motion_until_acknowledged(self):
        self.enable()
        self.stop.StopMove.return_value = 3104
        result = self.expect(502, "/live/api/command/stop", {})
        self.assertFalse(result["acknowledged"])
        self.stop.SetTimeout.assert_called_with(1.0)
        status = self.control.snapshot(self.lease)
        self.assertIn("停止移动尚未确认", status["warning"])
        self.assertEqual(status["allowed"], ["stop"])
        self.stop.StopMove.return_value = 0
        self.assertTrue(self.http("/live/api/command/stop", {})[1]["acknowledged"])
        self.assertFalse(self.control.snapshot(self.lease)["warning"])

    def test_background_retry_does_not_need_the_regular_sdk_lock(self):
        self.enable()
        done = Event()
        def retry():
            if self.stop.StopMove.call_count == 1:
                return 3104
            done.set()
            return 0

        self.stop.StopMove.side_effect = retry
        with self.control._sdk:
            self.expect(502, "/live/api/command/stop", {})
            self.assertTrue(self.http("/live/status", {})[1]["stop_failed"])
            self.assertTrue(done.wait(1))
        self.assertEqual(self.stop.StopMove.call_count, 2)
        self.sport.Move.assert_not_called()

    def test_lock_retires_jog_and_stop_is_always_available(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.expect(200, path, {"phase": "start", "token": "running123"})
        self.http("/live/disable", {})
        self.lease = ""
        self.expect(200, "/live/api/command/stop", {})
        self.assertTrue(self.stop.StopMove.called)
        self.expect(403, path, {"phase": "start", "token": "running123"})
