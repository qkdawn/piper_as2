import json
from html import unescape
from unittest.mock import Mock, patch

from dashboard_case import DashboardCase
from as2_live import MAX_AGE


class PostureTests(DashboardCase):
    def test_attitude_presets_are_bounded_and_use_one_euler_per_change(self):
        self.enable()
        path = "/live/api/command/"
        presets = {name: a.args for name, a in self.control.actions.items() if a.method == "Euler"}
        self.assertEqual(len(presets), 9)
        self.assertEqual(len(set(presets.values())), 9)
        for angles in presets.values():
            self.assertEqual(angles[0], 0)
            self.assertTrue(set(angles) <= {-.08, 0, .08})
        self.sport.Euler.return_value = 0
        for name, expected in (("pitch-up+yaw-right", (0, -.08, -.08)),
                               ("yaw-right", (0, 0, -.08)), ("euler-neutral", (0, 0, 0))):
            result = self.expect(200, path + name, {})
            self.assertTrue(result["acknowledged"])
            self.assertFalse(result["confirmed"])
            self.sport.Euler.assert_called_with(*expected)
            self.frame(15)
        self.assertEqual(self.sport.Euler.call_count, 3)
        self.sport.BalanceStand.assert_not_called()
        self.sport.Move.assert_not_called()
        self.sport.BodyPosition.assert_not_called()

    def test_continuous_attitude_levels_are_absolute_and_bounded(self):
        page = self.http("/real")[1].decode()
        configs = json.loads(unescape(page.split('data-poses="')[1].split('"')[0]))
        self.assertEqual(configs, {
            "fine": {"step": 1, "limit": 8, "interval": 70},
            "normal": {"step": 3, "limit": 12, "interval": 50},
            "brisk": {"step": 4, "limit": 16, "interval": 45},
        })
        self.enable()
        self.sport.Euler.return_value = 0
        levels = [(-1, 0), (-2, 1), (-8, 8), (0, 8), (8, -8), (-12, 12), (-16, 16), (16, -16), (0, 0)]
        for pitch, yaw in levels:
            data = self.expect(200, "/live/attitude", {"pitch": pitch, "yaw": yaw})
            self.assertTrue(data["acknowledged"])
            self.assertFalse(data["confirmed"])
            self.sport.Euler.assert_called_with(0, pitch/100, yaw/100)
            self.frame(15)
        self.assertEqual(self.sport.Euler.call_count, len(levels))
        self.sport.Move.assert_not_called()
        self.sport.BalanceStand.assert_not_called()

    def test_continuous_attitude_rejects_untrusted_levels_and_expired_control(self):
        path = "/live/attitude"
        valid = {"pitch": -1, "yaw": 2}
        self.expect(403, path, valid)
        self.enable()
        for bad in ([], {}, {"pitch": 0}, dict(valid, roll=0), dict(valid, yaw=17),
                    dict(valid, pitch=-17), dict(valid, yaw=True), dict(valid, yaw=0.5)):
            self.expect(400, path, bad)
        self.expect(403, path, valid, **{"X-AS2-Input-Epoch": "5"})
        self.expect(409, path, valid, **{"X-AS2-Time": "0"})
        self.frame(23)
        self.expect(409, path, valid)
        self.frame(15, progress=1)
        self.expect(409, path, valid)
        self.frame(15)
        self.control.received -= MAX_AGE + 0.1
        self.expect(403, path, valid)
        self.sport.Euler.assert_not_called()

    def test_attitude_rejects_conflicts_stale_input_and_non_euler_modes(self):
        self.enable()
        path = "/live/api/command/"
        for bad in ("roll-right+roll-left", "pitch-up+pitch-up", "yaw-left+forward", "roll-left+raise-body"):
            self.expect(404, path + bad, {})
        combo = path + "pitch-down+yaw-left"
        self.expect(403, combo, {}, **{"X-AS2-Input-Epoch":"123"})
        self.expect(409, combo, {}, **{"X-AS2-Time":"0"})
        self.frame(13)
        self.expect(409, combo, {})
        self.expect(409, path + "euler-neutral", {})
        self.frame(15, progress=1)
        self.expect(409, combo, {})
        self.assertFalse(self.sport.mock_calls)

    def test_live_commands_exclude_body_translation_and_roll(self):
        self.frame()
        self.expect(400, "/live/enable", {"position": True})
        self.enable()
        status = self.http("/live/status", {})[1]
        self.assertNotIn("position_error", status)
        for name in ("body-forward", "body-back", "body-left", "body-right",
                     "roll-left", "roll-right", "roll-left+pitch-up+yaw-right"):
            self.assertNotIn(name, status["allowed"])
            self.expect(404, "/live/api/command/" + name, {})
        self.assertFalse(self.sport.mock_calls)

    def shortcut(self, method, data=None, **headers):
        headers.setdefault("X-AS2-Confirm", method)
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
        return self.http("/live/api/shortcut/" + method, {} if data is None else data, **headers)

    def test_keyboard_covers_as2_sdk_and_dispatches_real_serializers(self):
        from as2_shortcuts import KEYS, is_sport
        from as2_webrtc import SportClient, AudioClient
        from tests.test_as2_sdk import SPORT, AUDIO, FakeConnection
        from unitree_webrtc_sdk.r1.audio import r1_audio_api
        methods = {a.method for a in self.control.actions.values()} | {"Move", "StopMove"}
        sport = {m for m in KEYS if is_sport(m)}
        self.assertEqual(methods | sport, set(SPORT) - {"HandShake", "SetAutoRecover", "BodyPosition"})
        self.assertFalse(methods & sport)
        self.assertEqual(len(KEYS), len({entry[0] for entry in KEYS.values()}))
        voice = {m: v[0] for m, v in AUDIO.items()}
        voice.update(PlayWavFile=1009, GetVuiMode=1007, SetVuiMode=1008, GetWakeupName=1011,
                     SetWakeupName=1012, GetAsrEnable=1013, SetAsrEnable=1014,
                     GetOfflineVoiceEnable=1015, SetOfflineVoiceEnable=1016)
        self.assertEqual(set(KEYS) - sport, set(voice))
        self.assertTrue({v for k, v in vars(r1_audio_api).items() if k.startswith("ROBOT_API_ID_AUDIO_")}
                        <= set(voice.values()))
        conn = FakeConnection()
        self.control.key_sport = SportClient(conn)
        self.control.audio = AudioClient(conn)
        self.control.key_sport.Init()
        self.control.audio.Init()
        self.enable()
        params = {
            "switch": {"enabled": 0}, "stance": {"enter": True}, "vui": {"mode": 2},
            "toggle": {"enabled": 1}, "wake": {"cn": "小宇"}, "wav": {"path": "/audio/test.wav"},
            "led": {"r": 12, "g": 20, "b": 40}, "volume": {"volume": 28},
            "speech": {"speaker": 0, "text": "你好" * 52}, "pcm": bytes(640),
        }
        for method, (_, _, kind, *modes) in KEYS.items():
            with self.subTest(method=method):
                self.frame()
                self.http("/live/status", {})
                code, result = self.shortcut(method, params.get(kind))
                self.assertEqual(code, 200, result)
                if method == "PlayStream":
                    conn.add_track.assert_called_once()
                    self.assertFalse(conn.sent)
                    # The first stop discards local PCM. With an empty queue,
                    # the later PlayStop shortcut reaches the native voice RPC.
                    self.assertEqual(self.shortcut("PlayStop")[0], 200)
                    self.assertFalse(conn.sent)
                    continue
                topic, packet = conn.sent.pop()
                self.assertEqual(topic, "rt/api/sport/request" if method in sport else "rt/api/voice/request")
                self.assertEqual(packet["header"]["identity"]["api_id"],
                                 SPORT[method][0] if method in sport else voice[method])
                value = json.loads(packet["parameter"])
                if kind == "stance":
                    self.assertEqual(value, {"data": 1})
                    self.frame(modes[0])
                    self.assertEqual(self.shortcut(method, {"enter": True})[0], 400)
                    self.assertEqual(self.shortcut(method, {"enter": False})[0], 200)
                    self.assertEqual(json.loads(conn.sent.pop()[1]["parameter"]), {"data": 0})
                elif kind == "switch":
                    self.assertEqual(value, {"data": 0})
                elif kind == "led":
                    self.assertEqual(value, {"R": 12, "G": 20, "B": 40})
                elif kind == "speech":
                    self.assertEqual(value["speaker_id"], 0)
                    self.assertEqual(value["text"], "你好" * 52)
                self.assertFalse(conn.sent)

    def test_shortcut_guards_and_no_fallback(self):
        self.control.key_sport = sport = Mock()
        self.control.audio = audio = Mock()
        self.assertEqual(self.shortcut("Dance1")[0], 403)
        self.enable()
        self.assertEqual(self.shortcut("FrontFlip", **{"X-AS2-Confirm": ""})[0], 403)
        self.assertEqual(self.shortcut("FrontFlip", **{"X-AS2-Input-Epoch": "9"})[0], 403)
        self.assertEqual(self.shortcut("FrontFlip", **{"X-AS2-Time": "1"})[0], 409)
        self.assertEqual(self.shortcut("Move")[0], 404)
        self.assertEqual(self.shortcut("CallApi")[0], 404)
        self.assertEqual(self.shortcut("SwitchJoystick", {"enabled": True})[0], 400)
        self.assertEqual(self.shortcut("SetVolume", {"volume": 101})[0], 400)
        self.assertEqual(self.shortcut("PlayStream", b"x")[0], 400)
        self.assertEqual(self.shortcut("PlayWavFile", {"path": "/test/../a.wav"})[0], 400)
        self.assertEqual(self.shortcut("LedControl", {"r": 0, "g": 0, "b": -1})[0], 400)
        self.frame(23)
        self.assertEqual(self.shortcut("Dance1")[0], 409)
        self.assertFalse(sport.mock_calls or audio.mock_calls)
        self.frame()
        sport.FrontFlip.return_value = 3203
        self.assertEqual(self.shortcut("FrontFlip")[0], 422)
        self.assertEqual(self.shortcut("FrontFlip")[0], 409)
        sport.FrontFlip.assert_called_once_with()
        self.sport.Move.assert_not_called()
        self.assertIn("FrontFlip", self.http("/live/status", {})[1]["shortcut_unsupported"])

    def test_long_gesture_allows_stop_but_not_new_motion(self):
        self.enable()
        self.control.key_sport = Mock()

        def while_running():
            self.assertEqual(self.http("/live/status", {})[1]["allowed"], ["stop"])
            self.assertEqual(self.shortcut("Heart")[0], 409)
            self.expect(200, "/live/api/command/stop", {})
            self.stop.StopMove.assert_called_once()
            return 0

        self.control.key_sport.Dance2.side_effect = while_running
        self.assertEqual(self.shortcut("Dance2")[0], 200)
        self.assertIsNone(self.control.running_key)

    def test_sit_and_exit_require_matching_live_posture(self):
        self.enable()
        sit = "/live/api/command/sit"
        rise = "/live/api/command/exit-sit"
        self.sport.Sit.side_effect = lambda enter: self.frame(23 if enter else 3) or 0
        self.expect(409, rise, {})
        self.frame(1)
        self.expect(409, sit, {})
        self.frame(3, progress=1)
        self.expect(409, sit, {})
        self.sport.Sit.assert_not_called()
        self.frame(3)
        data = self.expect(200, sit, {})
        self.assertTrue(data["confirmed"])
        self.assertCountEqual(data["allowed"], ["stop", "exit-sit"])
        self.sport.Sit.assert_called_once_with(True)
        self.expect(409, sit, {})
        self.expect(409, "/live/api/command/stand-down", {})
        data = self.expect(200, rise, {})
        self.assertTrue(data["confirmed"])
        self.assertEqual(data["state"]["fsm_id"], 3)
        self.sport.Sit.assert_called_with(False)
        self.assertEqual(self.sport.Sit.call_count, 2)
        self.sport.StandDown.assert_not_called()
        self.sport.Move.assert_not_called()

    def test_esc_exits_only_the_displayed_pose_and_keeps_full_control(self):
        for mode, method, args in [(23, "Sit", (False,)), (6, "LeftSideGait", (False,)),
                                    (7, "RightSideGait", (False,)), (8, "HandStand", (False,)),
                                    (9, "BipedStand", (False,)), (13, "BalanceStand", ()),
                                    (14, "BalanceStand", ()), (15, "BalanceStand", ())]:
            with self.subTest(mode=mode):
                self.enable()
                self.frame(mode)
                payload = self.http("/live/status", {})[1]["escape"]
                self.assertEqual(payload["kind"], "exit")
                self.assertEqual(payload["mode"], mode)
                target = getattr(self.sport, method)
                target.reset_mock()
                target.return_value = 0
                self.expect(200, "/live/escape", payload)
                self.expect(403, "/live/escape", payload)
                target.assert_called_once_with(*args)
                self.stop.StopMove.assert_not_called()
                resumed = self.control.snapshot(self.lease)
                self.assertTrue(resumed["armed"])
                self.assertEqual(resumed["input_epoch"], 1)
                self.expect(409, "/live/escape", payload, **{"X-AS2-Input-Epoch":"1"})
                self.http("/live/disable", {})

    def test_esc_does_not_reinterpret_stale_locked_or_transitional_input(self):
        self.enable()
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.expect(403, "/live/escape", key, **{"X-AS2-Lease": "other"})
        self.expect(403, "/live/escape", key, **{"X-AS2-Input-Epoch": "2"})
        self.expect(409, "/live/escape", key, **{"X-AS2-Time": "1"})
        self.expect(400, "/live/escape", {"mode":23})
        self.frame(6)
        self.frame(23)
        self.expect(409, "/live/escape", key)
        for mode in (0, 1, 2, 10, 11, 12, 19, 24, 26):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        for mode in (3, 4, 5, 50):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "stop")
        self.frame(23, progress=0.4)
        self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        self.expect(409, "/live/escape", key)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.control.received -= MAX_AGE + 0.1
        self.expect(403, "/live/escape", key)
        self.assertFalse(self.sport.mock_calls)
        self.stop.StopMove.assert_not_called()

    def seat_frame(self, i, *, speed=.001, spin=None, pitch=-.694, roll=.01):
        self.callback({"data":dict(mode=23, progress=1, error_code=0, stamp=dict(sec=0, nanosec=0),
                                   velocity=[speed, 0, 0],
                                   imu_state=dict(quaternion=[-.92,-.07,.33,-.19],
                                                  rpy=[roll,pitch,.41],
                                                  gyroscope=[.002 * (i % 3) if spin is None else spin, 0, 0]))})

    @patch("as2_live.monotonic")
    def test_stable_as2_sit_confirms_entry_and_accepts_only_explicit_checked_exit(self, clock):
        clock.return_value = 10
        self.enable()

        def sit(enter):
            if enter:
                for i in range(45):
                    clock.return_value = 10 + .05 * i
                    self.seat_frame(i)
                    if i % 10 == 0:
                        s = self.control.snapshot(self.lease)
                        if i < 40:
                            self.assertEqual(s["state"]["sit_phase"], "entering")
                            self.assertNotEqual(s["escape"]["kind"], "exit")
            return 0

        self.sport.Sit.side_effect = sit
        result = self.expect(200, "/live/api/command/sit", {})
        self.assertTrue(result["confirmed"])
        status = self.control.snapshot(self.lease)
        self.assertEqual(status["state"]["sit_phase"], "held")
        self.assertEqual(status["state"]["process_state"], 1)
        self.assertEqual(status["allowed"], ["stop"])
        self.assertFalse(self.control.motion_busy())
        self.sport.Sit.assert_called_once_with(True)
        self.sport.GetState.assert_not_called()
        self.expect(409, "/live/api/command/exit-sit", {})
        self.expect(409, "/live/api/command/stand-up", {})
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        key = status["escape"]
        self.expect(200, "/live/escape", key)
        self.sport.Sit.assert_called_with(False)
        self.expect(403, "/live/escape", key)
        after = self.control.snapshot(self.lease)
        self.assertEqual(after["state"]["sit_phase"], "exiting")
        self.assertNotEqual(after["escape"]["kind"], "exit")
        self.assertTrue(after["armed"])
        self.assertEqual(self.sport.Sit.call_count, 2)
        self.sport.Move.assert_not_called()

    def enable_seated(self, clock):
        for i in range(44):
            clock.return_value = 10 + .05 * i
            self.seat_frame(i)
        result = self.expect(200, "/live/enable", {"seat_only": True})
        self.lease = result["lease"]
        return self.control.snapshot(self.lease)["escape"]

    @patch("as2_live.monotonic")
    def test_held_sit_rechecks_motion_during_rpc_and_expires_on_gap(self, clock):
        key = self.enable_seated(clock)
        self.sport.GetState.side_effect = lambda: self.seat_frame(44, speed=.2) or (
            0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.expect(409, "/live/escape", key)
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        clock.return_value += MAX_AGE + .1
        self.seat_frame(45)
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        self.assertFalse(self.control.snapshot(self.lease)["check_sit"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_seated_hold_rejects_conflicting_query_or_stale_imu(self, clock):
        key = self.enable_seated(clock)
        for name, flag in (("NORMAL_WALK", "1"), ("SIT", "2"), (None, "1")):
            self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name=name, process_state=flag))
            self.expect(409, "/live/escape", key)
        clock.return_value += .3
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.expect(409, "/live/escape", key)
        self.assertTrue(self.control.snapshot(self.lease)["seat_only"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_persistent_busy_sit_does_not_infer_stability_from_invalid_or_moving_samples(self, clock):
        clock.return_value = 10.
        for bad in (dict(speed=.2), dict(spin=.3), dict(spin=0), dict(pitch=0), dict(roll=.4)):
            with self.subTest(bad=bad):
                for i in range(44):
                    clock.return_value += .05
                    self.seat_frame(i, **bad)
                self.assertEqual(self.control.snapshot()["state"]["sit_phase"], "unverified")
        self.sport.Sit.assert_not_called()

    def test_busy_sit_only_uses_independent_idle_confirmation(self):
        self.frame(23, progress=1)
        self.expect(409, "/live/enable", {"seat_only":True})
        self.control.pose_since -= 3
        self.expect(409, "/live/enable", {})
        data = self.expect(200, "/live/enable", {"seat_only":True})
        self.lease = data["lease"]
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["seat_only"])
        self.assertEqual(status["allowed"], ["stop"])
        key = status["escape"]
        self.assertEqual(key["kind"], "exit")
        self.expect(403, "/live/api/command/stand-up", {})
        self.assertEqual(self.shortcut("GetVolume")[0], 403)
        for result, reason in [((3104, None), "查询超时"), ((3203, None), "SDK 错误 3203"),
                               ((0, {"fsm_id":23,"process_state":1}), "忙碌"),
                               ((0, {"fsm_id":3,"process_state":0}), "已不是坐姿"),
                               ((0, {}), "缺少")]:
            self.sport.GetState.return_value = result
            response = self.expect(409, "/live/escape", key)
            self.assertIn(reason, response["error"])
            self.assertTrue(self.control.snapshot(self.lease)["seat_only"])
            self.sport.Sit.assert_not_called()
        self.sport.GetState.return_value = (0, {"fsm_id":"23","process_state":"0"})
        self.sport.Sit.return_value = 0
        self.expect(200, "/live/escape", key)
        self.assertFalse(self.control.snapshot(self.lease)["armed"])
        self.sport.Sit.assert_called_once_with(False)
        self.stop.StopMove.assert_not_called()

    def test_esc_rechecks_pose_after_get_state_and_respects_failed_stops(self):
        self.enable()
        self.frame(23, progress=1)
        self.control.pose_since -= 3
        key = self.control.snapshot(self.lease)["escape"]
        self.sport.GetState.side_effect = lambda: self.frame(3) or (0, {"fsm_id":23,"process_state":0})
        self.expect(409, "/live/escape", key)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.stop.StopMove.return_value = -1
        self.expect(502, "/live/api/command/stop", {})
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.expect(409, "/live/escape", key, **{"X-AS2-Input-Epoch":str(status["input_epoch"])})
        self.sport.Sit.assert_not_called()
