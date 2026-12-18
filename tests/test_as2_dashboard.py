"""End-to-end loopback tests with fake WebRTC transport, no robot connection."""
import json
import re
from pathlib import Path
from threading import Event, Thread
import time
from unittest.mock import Mock, patch
from tests.as2_fixture import LoopbackCase, SPORT, AUDIO, FakeAS2, webrtc_imports

with webrtc_imports():
    from dashboard import make_server
    from as2_live import LEASE, LOWSTATE_MAX_AGE, MAX_AGE, LiveControl


class DashboardTest(LoopbackCase):
    def assert_fields(self, actual, **expected):
        self.assertEqual({key: actual[key] for key in expected}, expected)

    def command(self, action, **options):
        return self.request("/live/api/command/" + action, {}, **options)

    def expire_feedback(self):
        with self.control.guard:
            self.control.received -= MAX_AGE + .1

    def setUp(self):
        self.conn = FakeAS2(threaded=False)
        self.serve(make_server(0, self.conn.ip, self.conn.source))
        self.sport = Mock(**{"Move.return_value": 0, "Euler.return_value": 0})
        self.control = LiveControl(self.conn, self.sport)
        self.stop = self.control.stop_client = Mock(**{"StopMove.return_value": 0})
        self.app.session.control = self.control
        self.lease = ""

    @property
    def callback(self):
        return self.conn.callbacks["rt/lf/sportmodestate"]

    @property
    def low_callback(self):
        return self.conn.callbacks["rt/lf/lowstate"]

    def frame(self, mode=3, progress=0, error=0):
        self.callback({"data": {"mode": mode, "progress": progress, "error_code": error}})

    def http(self, path, data=None, **extra):
        headers = {"X-AS2-Lease": self.lease, "X-AS2-Time": str(round(time.time()*1000)), **extra}
        return super().http(path, data, **headers)

    def test_single_origin_sensor_boundary(self):
        for path in ("/sensors/start", "/sensors/rtc", "/sensors/slam"):
            self.request(path, {}, Origin="http://example.org", expected=403)
        self.request("/sensors/unknown", expected=404)
        self.request("/rtc", Origin="http://example.org", expected=403)
        self.request("/sensors/slam", {"action":"unknown"}, expected=409)
        with patch("browser_rtc.network", side_effect=AssertionError("status must not consult Wi-Fi")):
            result = self.request("/sensors/slam", {"action":"status"})
            self.assertEqual(result["phase"], "offline")
        self.assertFalse(self.sport.mock_calls)

    def live_status(self, **headers):
        return self.request("/live/status", {}, **headers)

    def jog_forward(self, phase, token, **options):
        return self.request("/live/api/jog/forward", {"phase": phase, "token": token}, **options)

    def wait_for_stop(self):
        deadline = time.monotonic() + 1
        while (not self.stop.StopMove.called or self.control._stop_required) and time.monotonic() < deadline:
            time.sleep(.01)
        self.stop.StopMove.assert_called_once()

    def enable(self):
        self.frame()
        self.lease = self.request("/live/enable", {})["lease"]

    def test_linear_velocity_ramp_and_reversal(self):
        control = self.control
        jog = Mock(speeds=(.12, .08, .25), direction="forward", renewable=True)
        samples = []
        for tick in range(12):
            if tick == 4:
                jog.direction = "back"
            now = tick * .05
            control._velocity = control._ramp_velocity(jog, now)
            control._last_move = (jog, now)
            samples.append(round(control._velocity[0], 3))
        self.assertEqual(samples, [.03, .06, .09, .12, .09, .06, .03, 0, -.03, -.06, -.09, -.12])

    def test_wireless_axes_exclusive_expiring_and_neutral(self):
        body = dict(token="native-axes", revision=0, axes=[.1, -.2, .3, -.4])
        self.request("/live/wireless", body, expected=403)
        self.enable()
        for axes in ([0, 1], [0, 0, 0, 1.01], [0, 0, False, 0]):
            self.request("/live/wireless", dict(body, axes=axes), expected=400)
        self.request("/live/wireless", body)
        self.assertEqual(self.control.wireless_frame(), {
            "type": "msg", "topic": "rt/wirelesscontroller",
            "data": dict(lx=.1, ly=-.2, rx=.3, ry=-.4)})
        self.assertIsNone(self.control.wireless_frame())
        self.request("/live/steer", dict(token=body["token"], revision=1, direction="left"), expected=409)
        update = dict(body, revision=1, axes=[0, 0, .25, 0])
        self.request("/live/wireless", update)
        self.request("/live/wireless", update, expected=409)
        self.control._next_wireless = 0
        self.assertEqual(self.control.wireless_frame()["data"]["rx"], .25)
        self.jog_forward("stop", body["token"])
        self.request("/live/wireless", body, expected=409)
        for _ in range(4):
            self.control._next_wireless = 0
            self.assertFalse(any(self.control.wireless_frame()["data"].values()))
        self.assertIsNone(self.control.wireless_frame())
        self.sport.Move.assert_not_called()
        self.sport.Euler.assert_not_called()

    def test_wireless_watchdog_stops_without_browser_renewal(self):
        self.enable()
        self.request("/live/wireless", dict(token="lost-input", revision=0, axes=[0, .4, 0, 0]))
        self.wait_for_stop()
        self.assertFalse(any(self.control.wireless_frame()["data"].values()))

    def test_workbench_routes_load_one_local_module(self):
        index = self.request("/").decode()
        entry, = re.findall(r'<script type="module"[^>]+src="(/assets/[^"]+.js)"', index)
        self.assertTrue(self.request(entry))
        for path in ("/real", "/simulation", "/simulation?mode=mujoco", "/lab",
                     "/before/arm-test/python", "/sensors/", "/sensors/?replay=latest", "/pointcloud"):
            self.assertEqual(self.request(path).decode(), index)
        self.assertIsNone(self.app.navigation.worker)
        self.assertIsNone(self.app.simulation.process)
        self.assertFalse(self.sport.mock_calls)

    def test_pages_and_strict_simulation_separation(self):
        for path in ("/pointcloud/viewer", "/cloud"):
            self.request(path)
        for path in ("/walk", "/navigation", "/camera"):
            self.request(path, expected=302)
        self.enable()
        self.assert_control_boundary()
        self.request("/api/command/stand-up", {})
        self.assertEqual(self.request("/api/status")["state"]["fsm_id"], 2)
        self.assertEqual(self.live_status()["state"]["fsm_id"], 3)
        self.assertFalse(self.sport.mock_calls)

    def test_library_lists_completed_recordings_beyond_home_limit(self):
        from as2_platform import recent_recordings
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp, patch('as2_platform.WEB', Path(tmp) / 'web'):
            for i in range(5):
                name = f'as2-20261212T12000{i}-000000Z'
                folder = Path(tmp) / 'sensor-recordings' / name
                folder.mkdir(parents=True)
                (folder / 'metadata.yaml').write_text('  duration:\n    nanoseconds: 1200000000\n  message_count: 50\n')
                if i < 4:
                    (folder / (name + '.db3')).touch()
            all_items = recent_recordings(limit=None)
            self.assertEqual(len(all_items), 4)
            self.assertEqual(recent_recordings(), all_items[:3])
            self.assert_fields(all_items[0], name='as2-20261212T120003-000000Z', seconds=1.2)

    def test_overview_discards_expired_frames_without_touching_control(self):
        self.assertEqual(set(self.request('/api/overview')), {'recordings', 'sensors'})
        path = "/api/overview/live"
        self.assertIsNone(self.request(path)['mode'])
        self.frame()
        self.low_callback({"data": {"motor_state": [{"q": 0.12}] * 12}})
        self.assert_fields(self.request(path), mode=3, joints_rad=[0.12] * 12)
        self.control.received -= MAX_AGE + 1
        self.control.low_received -= LOWSTATE_MAX_AGE + 1
        self.assert_fields(self.request(path), mode=None, age_ms=None, rpy_deg=None, joints_rad=None)
        self.assertIsNotNone(self.control.frame)
        self.conn.is_connected = False
        self.assertEqual(self.request(path), {"connected": False})
        self.assertFalse(self.sport.mock_calls)

    def test_navigation_routes_are_isolated(self):
        for route in ("/kinematic-test", "/kinematic.js", "/api/lab", "/api/lab/nav2", "/api/lab/episode"):
            self.request(route, expected=404)
        self.request("/api/lab", {"op":"join"}, expected=404)
        self.request("/api/control", {"op":"launch"}, Origin="http://other", expected=403)
        self.request("/live/enable", b"", Origin="", expected=403)
        self.assertFalse(self.request("/api/state")["active"])
        self.assertIsNone(self.app.navigation.worker)
        self.assertFalse(self.sport.mock_calls)

    def test_no_implicit_authority_or_replay(self):
        self.assertFalse(self.live_status()["can_enable"])
        self.request("/live/enable", {}, expected=409)
        self.frame()
        self.assertTrue(self.live_status()["can_enable"])
        self.request("/live/enable", {"seat_only": "false"}, expected=400)
        self.request("/live/enable", {}, Origin="http://other", expected=403)
        self.command("stand-down", expected=403)
        self.enable()
        self.assertTrue(self.live_status()["can_steer"])
        other = self.live_status(**{"X-AS2-Lease": "wrong"})
        self.assertFalse(other["can_steer"] or other["can_enable"])
        self.request("/live/enable", {}, expected=409)
        self.command("stand-down", expected=409, **{"X-AS2-Time": "1"})
        self.command("stand-down", expected=403, **{"X-AS2-Lease": "wrong"})
        self.command("front-flip", expected=404)
        self.http("/live/disable", {})
        self.command("stand-down", expected=403)
        self.assertFalse(self.sport.mock_calls)

    def check_euler(self, steps):
        for n, (path, body, angles) in enumerate(steps, 1):
            with self.subTest(path=path, body=body):
                self.assert_fields(self.request(path, body), acknowledged=True, confirmed=False)
                self.sport.Euler.assert_called_with(*angles)
                self.assertEqual(self.sport.Euler.call_count, n)
                self.frame(15)
        self.sport.BalanceStand.assert_not_called()
        self.sport.Move.assert_not_called()
        self.sport.BodyPosition.assert_not_called()

    def test_attitude_presets_are_bounded_and_use_one_euler_per_change(self):
        self.enable()
        path = "/live/api/command/"
        presets = {name: a.args for name, a in self.control.actions.items() if a.method == "Euler"}
        levels = (-.08, 0, .08)
        self.assertCountEqual(presets.values(), [(0, pitch, yaw) for pitch in levels for yaw in levels])
        self.check_euler([
            (path + "pitch-up+yaw-right", {}, (0, -.08, -.08)),
            (path + "yaw-right", {}, (0, 0, -.08)),
            (path + "euler-neutral", {}, (0, 0, 0)),
        ])

    def test_continuous_attitude_levels_are_absolute_and_bounded(self):
        configs = self.request("/api/ui")["poses"]
        self.assertEqual(configs, {
            "fine": {"step": 0.4, "limit": 8, "interval": 25},
            "normal": {"step": 1, "limit": 12, "interval": 25},
            "brisk": {"step": 1.25, "limit": 16, "interval": 25},
        })
        self.enable()
        levels = [(-0.37, 1.25), (-1, 0), (-2, 1), (-8, 8), (0, 8), (8, -8), (-12, 12), (-16, 16), (16, -16), (0, 0)]
        self.check_euler(("/live/attitude", dict(pitch=p, yaw=y), (0, p/100, y/100)) for p, y in levels)

    def reject_stale(self, path, body):
        self.request(path, body, expected=403, **{"X-AS2-Lease": "other"})
        self.request(path, body, expected=403, **{"X-AS2-Input-Epoch": "9"})
        self.request(path, body, expected=409, **{"X-AS2-Time": "0"})

    def test_continuous_attitude_rejects_untrusted_levels_and_expired_control(self):
        path = "/live/attitude"
        valid = {"pitch": -1, "yaw": 2}
        self.request(path, valid, expected=403)
        self.enable()
        for bad in ([], {}, {"pitch": 0}, dict(valid, roll=0), dict(valid, yaw=17),
                    dict(valid, pitch=-17), dict(valid, yaw=True), dict(valid, yaw=16.01),
                    dict(valid, pitch="1"), dict(valid, yaw=float("inf"))):
            self.request(path, bad, expected=400)
        self.reject_stale(path, valid)
        for mode, progress in [(23, 0), (15, 1)]:
            self.frame(mode, progress)
            self.request(path, valid, expected=409)
        self.frame(15)
        self.expire_feedback()
        self.request(path, valid, expected=403)
        self.sport.Euler.assert_not_called()

    def test_attitude_rejects_conflicts_stale_input_and_non_euler_modes(self):
        self.enable()
        path = "/live/api/command/"
        for bad in ("roll-right+roll-left", "pitch-up+pitch-up", "yaw-left+forward", "roll-left+raise-body"):
            self.request(path + bad, {}, expected=404)
        combo = path + "pitch-down+yaw-left"
        self.reject_stale(combo, {})
        self.frame(13)
        self.request(combo, {}, expected=409)
        self.request(path + "euler-neutral", {}, expected=409)
        self.frame(15, progress=1)
        self.request(combo, {}, expected=409)
        self.assertFalse(self.sport.mock_calls)

    def test_live_page_and_commands_exclude_body_translation_and_roll(self):
        self.frame()
        self.request("/live/enable", {"position": True}, expected=400)
        self.enable()
        status = self.live_status()
        self.assertNotIn("position_error", status)
        for name in ("body-forward", "body-back", "body-left", "body-right",
                     "roll-left", "roll-right", "roll-left+pitch-up+yaw-right"):
            self.assertNotIn(name, status["allowed"])
            self.command(name, expected=404)
        self.assertFalse(self.sport.mock_calls)

    def shortcut(self, method, data=None, *, expected=200, **headers):
        headers.setdefault("X-AS2-Confirm", method)
        payload = {} if data is None else data
        return self.request("/live/api/shortcut/" + method, payload, expected=expected, **headers)

    def test_keyboard_covers_as2_sdk_and_dispatches_real_serializers(self):
        from as2_shortcuts import KEYS, is_sport
        from as2_live import AudioClient
        from unitree_webrtc_sdk.r1.audio import r1_audio_api
        methods = {a.method for a in self.control.actions.values()} | {"Move", "StopMove"}
        sport = {m for m in KEYS if is_sport(m)}
        self.assertEqual(methods | sport, set(SPORT) - {"HandShake", "SetAutoRecover", "BodyPosition"})
        self.assertFalse(methods & sport)
        self.assertEqual(len(KEYS), len({entry[0] for entry in KEYS.values()}))
        voice = {m: v[0] for m, v in AUDIO.items()}
        voice.update(PlayStream=1003, PlayWavFile=1009, GetVuiMode=1007, SetVuiMode=1008, GetWakeupName=1011,
                     SetWakeupName=1012, GetAsrEnable=1013, SetAsrEnable=1014,
                     GetOfflineVoiceEnable=1015, SetOfflineVoiceEnable=1016)
        self.assertEqual(set(KEYS) - sport, set(voice))
        self.assertTrue({v for k, v in vars(r1_audio_api).items() if k.startswith("ROBOT_API_ID_AUDIO_")}
                        <= set(voice.values()))
        conn = FakeAS2()
        self.control.key_sport = conn.sport_client()
        self.control.audio = AudioClient(conn)
        self.control.audio.Init()
        self.enable()
        params = {
            "switch": {"enabled": 0}, "stance": {"enter": True}, "vui": {"mode": 2},
            "toggle": {"enabled": 1}, "wake": {"cn": "小宇"}, "wav": {"path": "/audio/test.wav"},
            "led": {"r": 12, "g": 20, "b": 40}, "volume": {"volume": 28},
            "speech": {"speaker": 0, "text": "你好" * 52}, "pcm": {"samples": 320},
        }
        for method, (_, _, kind, *modes) in KEYS.items():
            with self.subTest(method=method):
                self.frame()
                self.live_status()
                self.shortcut(method, params.get(kind))
                if method == "PlayStream":
                    self.assertFalse(conn.sent)
                    continue
                value = (conn.parameters(self, SPORT[method][0]) if method in sport
                         else conn.parameters(self, voice[method], "voice"))
                if kind == "stance":
                    self.assertEqual(value, {"data": 1})
                    self.frame(modes[0])
                    self.shortcut(method, {"enter": True}, expected=400)
                    self.shortcut(method, {"enter": False})
                    self.assertEqual(json.loads(conn.sent.pop()[1]["parameter"]), {"data": 0})
                elif kind == "switch":
                    self.assertEqual(value, {"data": 0})
                elif kind == "led":
                    self.assertEqual(value, {"R": 12, "G": 20, "B": 40})
                elif kind == "speech":
                    self.assert_fields(value, speaker_id=0, text='你好' * 52)
                self.assertFalse(conn.sent)

    def test_shortcut_guards_and_no_fallback(self):
        self.control.key_sport = sport = Mock()
        self.control.audio = audio = Mock()
        self.shortcut("Dance1", expected=403)
        self.enable()
        self.shortcut("FrontFlip", expected=403, **{"X-AS2-Confirm": ""})
        self.shortcut("FrontFlip", expected=403, **{"X-AS2-Input-Epoch": "9"})
        self.shortcut("FrontFlip", expected=409, **{"X-AS2-Time": "1"})
        for method in ("Move", "CallApi"):
            self.shortcut(method, expected=404)
        for method, invalid in (("SwitchJoystick", dict(enabled=True)), ("SetVolume", dict(volume=101)),
                                ("PlayStream", dict(samples=480001)), ("PlayWavFile", dict(path="/test/../a.wav")),
                                ("LedControl", dict(r=0, g=0, b=-1))):
            with self.subTest(method=method):
                self.shortcut(method, invalid, expected=400)
        self.frame(23)
        self.shortcut("Dance1", expected=409)
        self.assertFalse(sport.mock_calls or audio.mock_calls)
        self.frame()
        sport.FrontFlip.return_value = 3203
        self.shortcut("FrontFlip", expected=422)
        self.shortcut("FrontFlip", expected=409)
        sport.FrontFlip.assert_called_once_with()
        self.sport.Move.assert_not_called()
        self.assertIn("FrontFlip", self.live_status()["shortcut_unsupported"])

    def test_long_gesture_allows_stop_but_not_new_motion(self):
        self.enable()
        self.control.key_sport = Mock()

        def while_running():
            self.assertEqual(self.live_status()["allowed"], ["stop"])
            self.shortcut("Heart", expected=409)
            self.command("stop")
            self.stop.StopMove.assert_called_once()
            return 0

        self.control.key_sport.Dance2.side_effect = while_running
        self.shortcut("Dance2")
        self.assertIsNone(self.control.running_key)

    def test_sit_and_exit_require_matching_live_posture(self):
        self.enable()
        self.sport.Sit.side_effect = lambda enter: self.frame(23 if enter else 3) or 0
        self.command("exit-sit", expected=409)
        for mode, progress in [(1, 0), (3, 1)]:
            self.frame(mode, progress)
            self.command("sit", expected=409)
        self.sport.Sit.assert_not_called()
        self.frame(3)
        data = self.command("sit")
        self.assertTrue(data["confirmed"])
        self.assertCountEqual(data["allowed"], ["stop", "exit-sit"])
        self.sport.Sit.assert_called_once_with(True)
        self.command("sit", expected=409)
        self.command("stand-down", expected=409)
        data = self.command("exit-sit")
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
                payload = self.live_status()["escape"]
                self.assert_fields(payload, kind='exit', mode=mode)
                target = getattr(self.sport, method)
                target.reset_mock()
                target.return_value = 0
                self.request("/live/escape", payload)
                self.request("/live/escape", payload, expected=403)
                target.assert_called_once_with(*args)
                self.stop.StopMove.assert_not_called()
                self.assert_fields(self.control.snapshot(self.lease), armed=True, input_epoch=1)
                self.request("/live/escape", payload, expected=409, **{"X-AS2-Input-Epoch":"1"})
                self.http("/live/disable", {})

    def test_esc_does_not_reinterpret_stale_locked_or_transitional_input(self):
        self.enable()
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.reject_stale("/live/escape", key)
        self.request("/live/escape", {"mode":23}, expected=400)
        self.frame(6)
        self.frame(23)
        self.request("/live/escape", key, expected=409)
        for kind, modes in {"lock": (0, 1, 2, 10, 11, 12, 19, 24, 26), "stop": (3, 4, 5, 50)}.items():
            for mode in modes:
                with self.subTest(mode=mode):
                    self.frame(mode)
                    self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], kind)
        self.frame(23, progress=0.4)
        self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        self.request("/live/escape", key, expected=409)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.expire_feedback()
        self.request("/live/escape", key, expected=403)
        self.assertFalse(self.sport.mock_calls)
        self.stop.StopMove.assert_not_called()

    def seat_frame(self, i, *, speed=.001, spin=None, pitch=-.694, roll=.01):
        self.callback({"data":dict(mode=23, progress=1, error_code=0, stamp=dict(sec=0, nanosec=0),
                                   velocity=[speed, 0, 0],
                                   imu_state=dict(quaternion=[-.92,-.07,.33,-.19],
                                                  rpy=[roll,pitch,.41],
                                                  gyroscope=[.002 * (i % 3) if spin is None else spin, 0, 0]))})

    def seat_samples(self, clock, *, check_entry=False, **motion):
        start = clock.return_value
        for i in range(45 if check_entry else 44):
            clock.return_value = start + .05 * i
            self.seat_frame(i, **motion)
            if check_entry and i in (0, 10, 20, 30, 40):
                status = self.control.snapshot(self.lease)
                if i < 40:
                    self.assertEqual(status["state"]["sit_phase"], "entering")
                    self.assertNotEqual(status["escape"]["kind"], "exit")

    @patch("as2_live.monotonic")
    def test_stable_as2_sit_confirms_entry_and_accepts_only_explicit_checked_exit(self, clock):
        clock.return_value = 10
        self.enable()

        def sit(enter):
            if enter:
                self.seat_samples(clock, check_entry=True)
            return 0

        self.sport.Sit.side_effect = sit
        self.assertTrue(self.command("sit")["confirmed"])
        status = self.control.snapshot(self.lease)
        self.assert_fields(status["state"], sit_phase="held", process_state=1)
        self.assertEqual(status["allowed"], ["stop"])
        self.assertFalse(self.control.motion_busy())
        self.sport.Sit.assert_called_once_with(True)
        self.sport.GetState.assert_not_called()
        self.command("exit-sit", expected=409)
        self.command("stand-up", expected=409)
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        key = status["escape"]
        self.request("/live/escape", key)
        self.sport.Sit.assert_called_with(False)
        self.request("/live/escape", key, expected=403)
        after = self.control.snapshot(self.lease)
        self.assertEqual(after["state"]["sit_phase"], "exiting")
        self.assertNotEqual(after["escape"]["kind"], "exit")
        self.assertTrue(after["armed"])
        self.assertEqual(self.sport.Sit.call_count, 2)
        self.sport.Move.assert_not_called()

    def enable_seated(self, clock):
        clock.return_value = 10
        self.seat_samples(clock)
        self.lease = self.request("/live/enable", {"seat_only": True})["lease"]
        return self.control.snapshot(self.lease)["escape"]

    @patch("as2_live.monotonic")
    def test_held_sit_rechecks_motion_during_rpc_and_expires_on_gap(self, clock):
        key = self.enable_seated(clock)
        self.sport.GetState.side_effect = lambda: self.seat_frame(44, speed=.2) or (
            0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.request("/live/escape", key, expected=409)
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        clock.return_value += MAX_AGE + .1
        self.seat_frame(45)
        status = self.control.snapshot(self.lease)
        self.assertEqual(status["state"]["sit_phase"], "unverified")
        self.assertFalse(status["check_sit"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_seated_hold_rejects_conflicting_query_or_stale_imu(self, clock):
        key = self.enable_seated(clock)
        for name, flag, delay in [("NORMAL_WALK", "1", 0), ("SIT", "2", 0), (None, "1", 0), ("SIT", "1", .3)]:
            with self.subTest(name=name, flag=flag, delay=delay):
                clock.return_value += delay
                self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name=name, process_state=flag))
                self.request("/live/escape", key, expected=409)
        self.assertTrue(self.control.snapshot(self.lease)["seat_only"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_persistent_busy_sit_does_not_infer_stability_from_invalid_or_moving_samples(self, clock):
        clock.return_value = 10.
        for bad in (dict(speed=.2), dict(spin=.3), dict(spin=0), dict(pitch=0), dict(roll=.4)):
            with self.subTest(bad=bad):
                clock.return_value += .05
                self.seat_samples(clock, **bad)
                self.assertEqual(self.control.snapshot()["state"]["sit_phase"], "unverified")
        self.sport.Sit.assert_not_called()

    def test_busy_sit_only_uses_independent_idle_confirmation(self):
        self.frame(23, progress=1)
        self.request("/live/enable", {"seat_only":True}, expected=409)
        self.control.pose_since -= 3
        self.request("/live/enable", {}, expected=409)
        self.lease = self.request("/live/enable", {"seat_only": True})["lease"]
        status = self.control.snapshot(self.lease)
        self.assert_fields(status, seat_only=True, allowed=['stop'])
        key = status["escape"]
        self.assertEqual(key["kind"], "exit")
        self.command("stand-up", expected=403)
        self.shortcut("GetVolume", expected=403)
        for result, reason in [((3104, None), "查询超时"), ((3203, None), "SDK 错误 3203"),
                               ((0, {"fsm_id":23,"process_state":1}), "忙碌"),
                               ((0, {"fsm_id":3,"process_state":0}), "已不是坐姿"),
                               ((0, {}), "缺少")]:
            self.sport.GetState.return_value = result
            response = self.request("/live/escape", key, expected=409)
            self.assertIn(reason, response["error"])
            self.assertTrue(self.control.snapshot(self.lease)["seat_only"])
            self.sport.Sit.assert_not_called()
        self.sport.GetState.return_value = (0, {"fsm_id":"23","process_state":"0"})
        self.sport.Sit.return_value = 0
        self.request("/live/escape", key)
        self.assertFalse(self.control.snapshot(self.lease)["armed"])
        self.sport.Sit.assert_called_once_with(False)
        self.stop.StopMove.assert_not_called()

    def test_esc_rechecks_pose_after_get_state_and_respects_failed_stops(self):
        self.enable()
        self.frame(23, progress=1)
        self.control.pose_since -= 3
        key = self.control.snapshot(self.lease)["escape"]
        self.sport.GetState.side_effect = lambda: self.frame(3) or (0, {"fsm_id":23,"process_state":0})
        self.request("/live/escape", key, expected=409)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.stop.StopMove.return_value = -1
        self.command("stop", expected=502)
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.request("/live/escape", key, expected=409, **{"X-AS2-Input-Epoch":str(status["input_epoch"])})
        self.sport.Sit.assert_not_called()

    def test_lowstate_has_independent_freshness_and_no_control_authority(self):
        self.assert_fields(self.live_status()["lowstate"], frames=0, age_ms=None)
        packet = {"data": {"imu_state": {"rpy": [0, 0, 0], "quaternion": [1, 0, 0, 0]},
                           "motor_state": [{"q": 0.1}] * 35}}
        self.low_callback(packet)
        data = self.live_status()
        self.assertEqual(data["sport_frames"], 0)
        self.assert_fields(data["lowstate"], fresh=True, rpy_deg=[0, 0, 0], joint_positions=12, joints_rad=[.1]*12)
        self.request("/live/enable", {}, expected=409)
        with self.control.guard:
            self.control.low_received -= LOWSTATE_MAX_AGE + .1
        self.enable()
        stale = self.live_status()["lowstate"]
        self.assert_fields(stale, frames=1, fresh=False, rpy_deg=None, joint_positions=None, joints_rad=None)
        self.expire_feedback()
        self.low_callback(packet)
        data = self.live_status()
        self.assert_fields(data, sport_frames=1, armed=False)
        self.assertEqual(data["lowstate"]["frames"], 2)
        self.assertFalse(self.sport.mock_calls)

    def test_weak_link_suspends_diagnostics_and_only_resumes_when_stable_and_locked(self):
        control = self.control
        self.enable()
        self.low_callback({"data": {"motor_state": [{"q": 0}]}})
        late_frame = self.low_callback
        with patch.object(control.low_sub, "Close", wraps=control.low_sub.Close) as pause, \
             patch.object(control.sub, "Close") as sport_close:
            for i in range(2):
                control.preview_budget.last_sport = time.monotonic() - 1
                self.frame()
                self.assertEqual(control.low_paused, bool(i))
            control._sample_link(time.monotonic())
            pause.assert_called_once()
            sport_close.assert_not_called()
        late_frame({"data": {"motor_state": [{"q": 1}]}})
        status = control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.assert_fields(status["lowstate"], paused=True, frames=1, joint_positions=None)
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
        self.low_callback({"data": {"motor_state": [{"q": 1}]}})
        self.assertEqual(control.snapshot()["lowstate"]["joint_positions"], 1)
        self.assertEqual(set(self.conn.callbacks), {"rt/lf/lowstate", "rt/lf/sportmodestate"})
        self.assertFalse(self.sport.mock_calls)

    def test_lowstate_counts_only_numeric_joint_fields_and_filters_zero_quaternion(self):
        self.low_callback({"data": {"imu_state": {"rpy": [0]*3, "quaternion": [0]*4},
                                    "motor_state": [{"q": 0}, {"q": False}, {}, {"q": float("nan")}]}})
        self.assert_fields(self.live_status()["lowstate"], joint_positions=1, rpy_deg=None)
        self.app.session.close()
        self.assertFalse(self.conn.callbacks)

    def test_zero_sensor_frame_retains_fsm_and_pauses_without_releasing_owner(self):
        self.enable()
        packet = dict(mode=0, progress=0, stamp=dict(sec=0, nanosec=0),
                      imu_state=dict(rpy=[0, 0, 0], quaternion=[0, 0, 0, 0], accelerometer=[0, 0, 0]))
        self.callback({"data": packet})
        data = self.live_status()
        self.assert_fields(data, armed=False, paused=True, input_reason="invalid")
        self.assert_fields(data["state"], fsm_id=0, rpy_deg=None)
        self.assertIn("全为零", data["warning"])
        self.command("recovery-stand", expected=403, **{"X-AS2-Input-Epoch":"1"})
        self.assertNotIn("recovery-stand", data["allowed"])
        self.request("/live/enable", {}, expected=409)
        packet["stamp"]["sec"] = 1
        packet["imu_state"]["quaternion"][0] = 1
        packet["imu_state"]["accelerometer"][2] = 9.81
        self.callback({"data": packet})
        normal = self.live_status()
        self.assertTrue(normal["armed"])
        self.assertFalse(normal["warning"])
        self.assertEqual(normal["state"]["rpy_deg"], [0, 0, 0])
        self.assertFalse(self.sport.mock_calls)

    @patch("as2_live.service_summary", return_value="ai_sport 已停止")
    def test_status_guard_and_timeout_diagnostic(self, summary):
        client = Mock()
        client.GetState.return_value = (3104, None)
        self.control.diagnose(client)
        self.assertIn("3104", self.live_status()["warning"])
        self.assertIn("ai_sport 已停止", self.live_status()["warning"])
        summary.assert_called_once_with(self.conn)
        self.frame(progress=0.3)
        self.request("/live/enable", {}, expected=409)
        self.enable()
        self.frame(error=1)
        self.assertFalse(self.live_status()["armed"])
        self.frame()
        self.command("stand-down", expected=403)
        self.enable()
        self.control.until -= LEASE
        self.command("stand-down", expected=403)
        self.assertTrue(self.live_status()["armed"])
        self.conn.is_connected = False
        self.assertFalse(self.live_status()["armed"])
        self.conn.is_connected = True
        self.frame()
        self.assertFalse(self.live_status()["armed"])
        self.assertFalse(self.sport.mock_calls)

    def test_state_readback_and_no_unverified_confirmation(self):
        self.enable()
        self.sport.SpeedLevel.return_value = 0
        result = self.command("speed-low")
        self.assert_fields(result, acknowledged=True, confirmed=False)
        self.assertNotIn("speed_level", result["state"])
        self.sport.SpeedLevel.assert_called_once_with(0)
        self.sport.SwitchGait.side_effect = lambda n: self.frame(3 + n) or 0
        result = self.command("gait-run")
        self.assert_fields(result, acknowledged=True, confirmed=True)
        self.assert_fields(result["state"], fsm_id=4, process_state=0)
        self.sport.SwitchGait.assert_called_once_with(1)
        self.sport.SwitchGait.side_effect = lambda n: 3104
        self.assertFalse(self.command("gait-climb", expected=502)["acknowledged"])
        self.assertEqual(self.live_status()["state"]["fsm_id"], 4)
        self.sport.Move.assert_not_called()
        self.sport.StandDown.side_effect = lambda: self.frame(1) or 0
        result = self.command("stand-down")
        self.assertTrue(result["confirmed"])
        self.sport.StandDown.assert_called_once_with()
        self.command("stand-down", expected=409)

    @patch("as2_live.monotonic")
    def test_sport_frame_timeout_boundary(self, clock):
        clock.return_value = 0.0
        self.enable()
        for age in (.501, .600, .650):
            clock.return_value = age
            state = self.control.snapshot(self.lease)
            self.assert_fields(state, armed=True, paused=False, input_epoch=0)
        clock.return_value = .651
        state = self.control.snapshot(self.lease)
        self.assert_fields(state, paused=True, input_epoch=1)
        self.assertNotIn("forward", state["allowed"])
        self.assertFalse(self.sport.mock_calls)

    def test_delayed_move_loop_only_dispatches_latest_direction_and_drops_released_input(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        token = "delayed-loop"
        self.request("/live/api/jog/forward", dict(phase="start", token=token, speeds=[.24, .11, .5]))
        for i, direction in enumerate(("left", "right", "forward+turn-left"), 1):
            self.request("/live/steer", dict(token=token, revision=i, direction=direction))
        self.sport.Move.assert_not_called()
        loop.call_soon_threadsafe.assert_called_once()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_called_once_with(.06, 0, .125)
        timing = self.control.snapshot()["timing"]
        self.assertGreaterEqual(timing["move_merged"], 3)
        self.assertIsNotNone(timing["move_wait_ms"])
        self.request("/live/steer", dict(token=token,revision=4,direction="right"))
        self.jog_forward("stop", token)
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_called_once()
        self.stop.StopMove.assert_called_once()

    def test_move_on_actual_sdk_event_loop_does_not_replay_delayed_ticks(self):
        stalled, resume = Event(), Event()
        transport = FakeAS2()
        control = self.control
        control._move_loop = transport.loop
        control.sport = transport.sport_client()
        self.enable()
        token = "event-loop-test"
        transport.loop.call_soon_threadsafe(lambda: (stalled.set(), resume.wait(2)))
        try:
            self.assertTrue(stalled.wait(1))
            self.jog_forward("start", token)
            time.sleep(.11)
            self.request("/live/steer", dict(token=token, revision=1, direction="right"))
            self.assertFalse(transport.published.is_set())
        finally:
            resume.set()
        self.assertTrue(transport.published.wait(.3))
        self.jog_forward("stop", token)
        self.assertTrue(transport.on_loop)
        while transport.sent:
            actual = transport.parameters(self, 1008)
            self.assertEqual((actual["x"], actual["z"]), (0, 0))
            self.assertTrue(-.08 <= actual["y"] < 0)
        self.assertGreaterEqual(control.snapshot()["timing"]["move_merged"], 1)

    def test_stale_sport_feedback_cancels_callback_already_in_sdk_loop(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        self.jog_forward("start", "delayed-start")
        self.expire_feedback()
        self.frame()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_not_called()
        self.assertIsNone(self.control._current)

    def test_steer_keeps_speed_and_token_until_stop(self):
        self.enable()
        token = "steer-live-key"
        path = "/live/api/jog/forward"
        self.request(path, dict(token=token, phase="start", speeds=[.19, .11, .33]))
        self.sport.Move.assert_called_with(.19, 0, 0)
        self.request(path, dict(token=token, phase="renew", profile="brisk"), expected=400)
        self.request(path, dict(token=token, phase="renew", speeds=[.48, .24, .85]), expected=400)
        self.request("/live/steer", dict(token=token, direction="right", revision=1,
                                         speeds=[.48, .24, .85]), expected=400)
        self.jog_forward("renew", token)
        steps = [("right", (0, -.11, 0)), ("forward+turn-left", (.19, 0, .33)), ("forward", (.19, 0, 0))]
        for revision, (direction, expected) in enumerate(steps, 1):
            self.frame()
            moved = Event()

            def move(*velocity):
                if velocity == expected:
                    moved.set()
                return 0

            self.sport.Move.side_effect = move
            data = dict(token=token, direction=direction, revision=revision)
            self.request("/live/steer", data)
            self.assertTrue(moved.wait(.3), direction)
            self.request("/live/steer", dict(data, direction="back"), expected=409)
            if direction != "forward":
                self.jog_forward("renew", token, expected=409)
            self.request("/live/api/jog/" + direction, dict(phase="renew", token=token))
            self.stop.StopMove.assert_not_called()
        # Malformed settings cannot suppress a release.
        stop = dict(token=token, phase="stop", speeds="bad", profile=None)
        self.assertIn(self.http(path, stop)[0], (200, 202))
        self.wait_for_stop()
        self.request("/live/steer", dict(data, revision=4), expected=409)
        self.sport.SpeedLevel.assert_not_called()

    def test_ui_defaults_to_env_ip_without_exposing_key(self):
        key = "ab" * 16
        with patch("as2_config.local_device", return_value=("192.168.10.42", key)):
            self.assertEqual(self.request("/api/ui")["ip"], self.conn.ip)
            self.app.default_ip = ""
            config = self.request("/api/ui")
            self.assertEqual(config["ip"], "192.168.10.42")
            self.assertNotIn(key, json.dumps(config))

    def test_explicit_move_settings_require_live_lease_and_strict_axes(self):
        config = self.request("/api/ui")
        self.assertNotIn("speeds", config)
        self.assert_fields(config["motion"], defaults=[.12, .08, .25], limits=[.48, .24, .85])
        body = dict(token="custom-move", phase="tap", speeds=[.23, .11, .4])
        path = "/live/api/jog/back+right+turn-left"
        self.request(path, body, expected=403)
        self.request("/api/jog/forward", body, expected=400)
        self.enable()
        for speeds in (None, {}, "normal", [], [.1, .2], [.1, .2, .3, .4], [0, .1, .1],
                       [.1, -.2, .1], [.1, .1, False], [.1, ".1", .2], [.1, .1, float("nan")],
                       [float("inf"), .1, .1], [.481, .1, .1], [.1, .241, .1], [.1, .1, .851]):
            with self.subTest(speeds=speeds):
                self.frame()
                self.request(path, dict(body, speeds=speeds), expected=400)
        self.request(path, dict(body, profile="fine"), expected=400)
        self.sport.Move.assert_not_called()
        self.request(path, body)
        vx, vy, yaw = self.sport.Move.call_args.args
        self.assertAlmostEqual(vx, -.23 / 2**.5)
        self.assertAlmostEqual(vy, -.11 / 2**.5)
        self.assertEqual(yaw, .4)
        self.wait_for_stop()
        self.sport.SpeedLevel.assert_not_called()
        self.sport.SwitchGait.assert_not_called()

    def test_jog_combination_and_speed_allowlists(self):
        self.enable()
        path = "/live/api/jog/"
        diagonal = path + "back+right+turn-right"
        invalid = ("forward+back", "left+right", "turn-left+turn-right", "left+left", "forward+sit")
        for bad in invalid:
            self.request(path + bad, dict(phase="start", token="invalid-key"), expected=404)
        for bad in (1, None, {}, [1, 2, 3], "turbo"):
            self.request(diagonal, dict(token="speed-brisk", phase="tap", profile=bad), expected=400)
        self.sport.Move.assert_not_called()
        self.assertEqual(len(self.control.jogs), 26)
        for vx, vy, yaw in self.control.jogs.values():
            self.assertLessEqual(vx**2 + vy**2, 1.000001)
            self.assertLessEqual(abs(yaw), 1)
        for params, x, y, z in (({}, .12, .08, .25), ({"profile": "brisk"}, .48, .24, .85),
                                ({"speeds": [.48, .24, .85]}, .48, .24, .85)):
            self.frame()
            token = "speed-" + next(iter(params), "default")
            self.request(diagonal, dict(token=token, phase="start", **params))
            vx, vy, yaw = self.sport.Move.call_args.args
            self.assertAlmostEqual(vx, -x / 2**.5)
            self.assertAlmostEqual(vy, -y / 2**.5)
            self.assertEqual(yaw, -z)
            for bad in invalid:
                self.request("/live/steer", dict(token=token, direction=bad, revision=1), expected=409)
            status, _ = self.http(path + "stop", dict(phase="stop", token=token))
            if status == 202:
                self.control._stop_job.result(timeout=1)
            else:
                self.assertEqual(status, 200)

    def test_steer_rejects_foreign_expired_or_stale_input(self):
        self.enable()
        data = dict(token="validated-hold", direction="right", revision=1)
        self.request("/live/steer", {}, expected=400)
        self.request("/live/steer", data, expected=403)
        self.jog_forward("start", data["token"])
        self.reject_stale("/live/steer", data)
        for change, status in [(dict(token="other-key"), 409), (dict(direction="stand-up"), 409),
                               (dict(revision=True), 400)]:
            with self.subTest(change=change):
                self.request("/live/steer", data | change, expected=status)
        with self.control._motion:
            self.control._current.expires = time.monotonic() - 1
        self.request("/live/steer", data, expected=409)
        self.assertTrue(all(c.args == (.12,0,0) for c in self.sport.Move.call_args_list))

    def interrupt_held_jog(self, *, recover_before_poll=False):
        self.enable()
        token = "held-test-key"
        self.assertFalse(self.jog_forward("start", token)["confirmed"])
        self.expire_feedback()
        if recover_before_poll:
            self.frame()
        self.wait_for_stop()
        self.sport.Move.assert_called_once()
        self.jog_forward("renew", token, expected=403)
        return token

    def test_gap_between_polls_cannot_restart_held_motion(self):
        self.interrupt_held_jog(recover_before_poll=True)
        self.assertTrue(self.live_status()["armed"])

    def test_jog_stops_on_stale_state(self):
        token = self.interrupt_held_jog()
        paused = self.live_status()
        self.assert_fields(paused, paused=True, armed=False)
        self.assertNotIn("forward", paused["allowed"])
        self.command("speed-low", expected=403)
        self.request("/live/enable", {}, expected=409)
        self.frame()
        self.assert_fields(self.live_status(), armed=True, paused=False, input_epoch=1)
        self.jog_forward("start", "delayed123", expected=403)
        self.command("speed-low", expected=403)
        self.sport.SpeedLevel.assert_not_called()
        self.sport.Move.assert_called_once()
        headers = {"X-AS2-Input-Epoch":"1"}
        self.jog_forward("renew", token, expected=409, **headers)
        self.jog_forward("start", "newpress123", **headers)

    def test_feedback_gap_is_counted_once_across_recovery(self):
        now = 10.0
        with patch("as2_live.monotonic", lambda: now), patch("as2_feedback.monotonic", lambda: now):
            self.enable()
            for count in (1, 2):
                now += 1.3
                status = self.live_status()
                self.assertTrue(status["paused"])
                self.assertEqual(status["timing"]["interruptions_60s"], count)
                self.frame()
                status = self.live_status()
                self.assert_fields(status["timing"], sport_gap_ms=1300, sport_interruptions=count,
                                   reduced=count == 2)
                self.assert_fields(status, armed=True, input_epoch=count)
            self.assertFalse(self.sport.mock_calls)

    def test_heartbeat_failure_is_distinct_from_a_sport_gap(self):
        self.enable()
        self.conn.datachannel.pub_sub.connection_lost_reason = "no heartbeat response from robot for 8.0s"
        self.conn.is_connected = False
        status = self.live_status()
        self.assertFalse(status["connected"] or status["armed"] or status["paused"])
        self.assertIn("心跳超时", status["warning"])
        self.assertIsNone(self.control.owner)

    @patch("as2_live.monotonic")
    def test_long_frame_gap_keeps_polling_owner_but_invalidates_input(self, clock):
        clock.return_value = 10
        self.enable()
        for seconds in range(1, 12):
            clock.return_value = 10 + seconds
            status = self.live_status()
            self.assert_fields(status, connected=True, paused=True, armed=False, age_ms=seconds*1000, input_epoch=1)
            self.assertNotIn("forward", status["allowed"])
        until = self.control.until
        clock.return_value += .1
        other = self.live_status(**{"X-AS2-Lease":"other"})
        self.assertFalse(other["paused"] or other["armed"])
        self.assertEqual(self.control.until, until)
        self.frame()
        self.assertTrue(self.live_status()["armed"])
        self.command("speed-low", expected=403)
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
        self.request("/live/enable", {}, expected=409, **{"X-AS2-Lease":"other"})
        clock.return_value += 60
        self.frame()
        self.command("speed-low", expected=403, **{"X-AS2-Input-Epoch":"1"})
        self.assert_fields(self.live_status(), armed=True, input_epoch=1, input_reason='heartbeat')
        self.command("speed-low", expected=403)
        self.assertFalse(self.sport.mock_calls)

    def test_pause_retires_motion_reserves_owner_and_ignores_duplicate_pause(self):
        self.enable()
        self.jog_forward("start", "old-hold")
        self.http("/live/pause", {}, **{"X-AS2-Lease":"other"})
        self.assertEqual(self.control.input_epoch, 0)
        self.http("/live/pause", {})
        self.assertIsNone(self.control._current)
        self.assert_fields(self.live_status(**{"X-AS2-Background":"1"}), paused=True, allowed=['stop'])
        self.assertEqual(self.control.until, 0)
        self.jog_forward("start", "late-key", expected=403)
        self.wait_for_stop()
        self.frame()
        self.assert_fields(self.live_status(**{"X-AS2-Reset-Input":"1"}), armed=True, input_epoch=1)
        self.jog_forward("renew", "old-hold", expected=403)
        self.jog_forward("start", "new-hold", **{"X-AS2-Input-Epoch":"1"})
        self.http("/live/pause", {})
        self.assertEqual(self.control._current.token, "new-hold")
        self.http("/live/disable", {})

    def test_resume_repeats_lost_blur_and_does_not_undo_explicit_lock(self):
        self.enable()
        self.assert_fields(self.live_status(**{"X-AS2-Reset-Input":"1"}), input_epoch=1, input_reason='focus')
        self.http("/live/pause", {}, **{"X-AS2-Input-Epoch":"1"})
        self.http("/live/disable", {})
        self.assertFalse(self.live_status()["armed"])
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

    def test_slow_stop_runs_once_in_background_without_replaying_keys(self):
        self.enable()
        self.jog_forward("start", "first-key")
        entered, release = Event(), Event()
        def delayed():
            entered.set()
            return 0 if release.wait(2) else 3104

        self.stop.StopMove.side_effect = delayed
        try:
            data = self.jog_forward("stop", "first-key", expected=202)
            self.assert_fields(data, acknowledged=False, stop_pending=True)
            self.assertTrue(entered.wait(1))
            job = self.control._stop_job
            self.command("stop", expected=202)
            self.frame()
            pending = self.live_status()
            self.assert_fields(pending, armed=True, stop_pending=True, warning="正在停止移动", allowed=["stop"])
            self.assertIsNone(self.control._current)
            self.stop.SetTimeout.assert_called_with(1.0)
            fresh = {"X-AS2-Input-Epoch":str(pending["input_epoch"])}
            self.jog_forward("start", "second-key", expected=409, **fresh)
            self.command("sit", expected=409, **fresh)
            self.sport.Sit.assert_not_called()
            self.stop.StopMove.assert_called_once()
        finally:
            release.set()
        job.result(timeout=1)
        complete = self.control.snapshot(self.lease)
        self.assertFalse(complete["stop_pending"] or complete["warning"])
        self.jog_forward("renew", "first-key", expected=409, **fresh)
        self.sport.Move.assert_called_once()
        self.stop.StopMove.assert_called_once()

    def test_stop_bypasses_busy_sport_client(self):
        import asyncio
        entered, release = Event(), Event()

        class DelayedTransport(FakeAS2):
            async def request(self, topic, packet, timeout):
                result = await super().request(topic, packet, timeout)
                if packet["header"]["identity"]["api_id"] != 1003:
                    entered.set()
                    await asyncio.to_thread(release.wait, 2)
                return result

        transport = DelayedTransport()
        packets = transport.calls
        self.control._client = transport.sport_client()
        self.control.stop_client = transport.sport_client()
        self.enable()
        response = []
        busy = Thread(target=lambda: response.append(self.http("/live/api/command/speed-low", {})))
        busy.start()
        try:
            self.assertTrue(entered.wait(1))
            reply = self.command("stop")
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
        result = self.command("stop", expected=502)
        self.assertFalse(result["acknowledged"])
        self.stop.SetTimeout.assert_called_with(1.0)
        status = self.control.snapshot(self.lease)
        self.assertIn("停止移动尚未确认", status["warning"])
        self.assertEqual(status["allowed"], ["stop"])
        self.stop.StopMove.return_value = 0
        self.assertTrue(self.command("stop")["acknowledged"])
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
            self.command("stop", expected=502)
            self.assertTrue(self.live_status()["stop_failed"])
            self.assertTrue(done.wait(1))
        self.assertEqual(self.stop.StopMove.call_count, 2)
        self.sport.Move.assert_not_called()

    def test_lock_retires_jog_and_stop_is_always_available(self):
        self.enable()
        self.jog_forward("start", "running123")
        self.http("/live/disable", {})
        self.lease = ""
        self.command("stop")
        self.assertTrue(self.stop.StopMove.called)
        self.jog_forward("start", "running123", expected=403)

    @patch("as2_live.service_summary", return_value="ai_sport 运行中")
    def test_attitude_from_http_through_real_sdk_serialization(self, summary):
        self.app.session.close()
        self.conn = FakeAS2()
        with patch("webrtc_server.VideoClient"), patch("as2_live.SportClient") as diagnostic:
            diagnostic.return_value.GetState.return_value = (3104, None)
            self.app.session.attach(self.conn)
            self.enable()
            self.assertFalse(self.conn.sent)
            result = self.request("/live/attitude", {"pitch": -2.5, "yaw": 5})
            self.assertFalse(result["confirmed"])
            self.assertEqual(self.conn.parameters(self, 1007), {"x": 0, "y": -.025, "z": .05})
            self.assertFalse(self.conn.sent)
            self.assertEqual(len(self.conn.calls), 1)
            self.assertAlmostEqual(self.conn.calls[0][1], MAX_AGE)

    def test_readonly_diagnostics_are_isolated(self):
        from websockets.sync.client import connect
        self.app.session.close()
        self.assertEqual(self.request("/diagnostics"), self.request("/"))
        url = self.origin.replace("http:", "ws:")
        with patch("browser_rtc.answer", return_value=dict(ip=self.conn.ip, answer={})):
            with connect(url + "/diagnostics/rtc", origin=self.origin, proxy=None) as ws:
                ws.send("{}")
                self.assertIn("answer", json.loads(ws.recv(2)))
                ws.send('{"validated":true}')
                self.assertTrue(json.loads(ws.recv(2))["connected"])
                self.assertFalse(self.live_status()["connected"])
                self.request("/live/enable", {}, expected=409)
                with connect(url + "/rtc", origin=self.origin, proxy=None) as other:
                    self.assertIn("error", json.loads(other.recv(2)))
                self.request("/disconnect", {})
                with patch.object(self.app.diagnostics.camera, "frame", return_value=b"jpeg"):
                    self.assertEqual(self.request("/diagnostics/snapshot", {}), b"jpeg")
                self.assertFalse(self.request("/diagnostics/disconnect", {})["connected"])

    def test_browser_session_single_owner_and_cleanup(self):
        from websockets.exceptions import InvalidStatus
        from websockets.sync.client import connect
        self.app.session.close()
        url = self.origin.replace("http:", "ws:") + "/rtc"
        with self.assertRaises(InvalidStatus) as denied:
            connect(url, origin="http://example.org", proxy=None)
        self.assertEqual(denied.exception.response.status_code, 403)
        with patch("browser_rtc.answer", return_value=dict(ip=self.conn.ip, answer={})):
            with connect(url, origin=self.origin, proxy=None) as ws:
                ws.send("{}")
                self.assertEqual(json.loads(ws.recv(2))["ip"], self.conn.ip)
                ws.send('{"challenge":"test"}')
                self.assertIn("response", json.loads(ws.recv(2)))
                ws.send('{"validated":true}')
                self.assertTrue(json.loads(ws.recv(2))["connected"])
                self.assertFalse(self.live_status()["armed"])
                self.request("/diagnostics/disconnect", {})
                with connect(url, origin=self.origin, proxy=None) as second:
                    self.assertIn("error", json.loads(second.recv(2)))
                self.assertTrue(self.live_status()["connected"])
            for _ in range(50):
                if not self.live_status()["connected"]:
                    return
                time.sleep(.02)
            self.fail("session remained connected")
