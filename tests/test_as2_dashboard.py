"""End-to-end loopback tests with fake WebRTC transport, no robot connection."""
from http.client import HTTPConnection
from html import unescape
import json
import re
from pathlib import Path
import sys
from threading import Event, Thread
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
        self.sport.Move.return_value = 0
        self.control = LiveControl(self.conn, self.sport)
        self.stop = self.control.stop_client = Mock()
        self.stop.StopMove.return_value = 0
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
                     data if data is None or isinstance(data, bytes) else json.dumps(data), headers)
        response = conn.getresponse()
        result = response.read()
        conn.close()
        if response.getheader("Content-Type", "").startswith("application/json"):
            result = json.loads(result)
        return response.status, result

    def request(self, path, data=None, *, expected=200, **headers):
        code, body = self.http(path, data, **headers)
        self.assertEqual(code, expected, (path, body))
        return body

    def test_single_origin_sensor_boundary(self):
        for path in ("/sensors/start", "/sensors/rtc", "/sensors/slam"):
            self.request(path, {}, Origin="http://example.org", expected=403)
        self.request("/sensors/unknown", expected=404)
        self.assertEqual(self.http("/rtc", Origin="http://example.org")[0], 403)
        self.request("/sensors/slam", {"action":"unknown"}, expected=409)
        with patch("browser_rtc.network", return_value="wifi"):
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
        data = self.request("/live/enable", {})
        self.lease = data["lease"]

    def test_pages_share_navigation_but_isolate_controls(self):
        pages = {
            "/": "twin recentList",
            "/real": ("live drive-stage stick-toggle rig-view sdk-panel camera-frame device-controls "
                      "sport-rate low-rate joint-count sport-interruptions"),
            "/simulation": "device-controls launch capture replay plan go cancel map world showLaser showCloud",
            "/simulation?mode=mujoco": "robot trace jointFeedback viewpoint markers",
            "/sensors/": "browserLink source connect record finish recTopics inspector cloud video twin",
            "/sensors/?replay=latest": ("showMap showRecording libraryTemplate playbackTemplate "
                                        "resourceSearch replayDiagnostics walkPanel"),
        }
        for path, controls in pages.items():
            with self.subTest(path=path):
                html = self.request(path).decode()
                nav = html.split('<nav aria-label="平台导航">')[1].split('</nav>')[0]
                self.assertEqual(nav.count('aria-current="page"'), 1)
                titles = re.findall('>([^<>]+)</a>', nav)
                self.assertEqual(titles, ['工作台', '真机控制', '感知采集', '地图导航', '仿真实验', '数据中心'])
                ids = re.findall(' id="([^"]+)"', html)
                self.assertEqual(len(ids), len(set(ids)))
                self.assertFalse(set(controls.split()) - set(ids))
                self.assertEqual("walkPanel" in ids, "replay" in path)
                self.assertEqual("/drive-sticks.js" in html, path == "/real")
                self.assertEqual("/live.js" in html, path == "/real")
        capture = self.request("/sensors/").decode()
        self.assertEqual(re.findall('data-view="([^"]+)"', capture), ["cloud", "camera", "robot"])
        for source in ("wifi", "wired", "rtc"):
            self.assertIn(f'value="{source}"', capture)
        self.assertIsNone(self.app.navigation.worker)
        self.assertIsNone(self.app.simulation.process)
        self.assertFalse(self.sport.mock_calls)

    def test_experiment_modes(self):
        for path in ("/simulation", "/lab", "/simulation?mode=mujoco"):
            html = self.request(path).decode()
            self.assertIn('href="/pointcloud"', html)
            self.assertIn('href="/simulation?mode=mujoco"', html)
            if "mujoco" in path:
                self.assertNotIn('id="launch"', html)
                ops = set(re.findall('data-op="([^"]+)"', html))
                self.assertEqual(ops, set("start resume slow pause step reset stop".split()))
            else:
                self.assertNotIn('data-op=', html)
                self.assertEqual(set(re.findall('data-key="([^"]+)"', html)), set("QWEASD"))

    def test_pages_and_strict_simulation_separation(self):
        for path in ("/live.js", "/dashboard.css", "/assets/as2-camera.js", "/pointcloud",
                     "/pointcloud/viewer", "/assets/as2.js", "/viewer.js", "/cloud", "/drive.css",
                     "/drive.js", "/drive-twin.js", "/drive-sticks.js", "/workspace.css", "/workspace.js"):
            self.request(path)
        for path in ("/walk", "/camera"):
            self.request(path, expected=302)
        self.enable()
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
            self.assertEqual(all_items[0]['name'], 'as2-20261212T120003-000000Z')
            self.assertEqual(all_items[0]['seconds'], 1.2)

    def test_overview_discards_expired_frames_without_touching_control(self):
        self.assertEqual(set(self.request('/api/overview')), {'recordings', 'sensors'})
        self.assertIsNone(self.request('/api/overview/live')['mode'])
        self.frame()
        self.low_callback({"data": {"motor_state": [{"q": 0.12}] * 12}})
        path = "/api/overview/live"
        data = self.request(path)
        self.assertEqual(data["mode"], 3)
        self.assertEqual(data["joints_rad"], [0.12] * 12)
        self.control.received -= MAX_AGE + 1
        self.control.low_received -= LOWSTATE_MAX_AGE + 1
        data = self.request(path)
        for field in ("mode", "age_ms", "rpy_deg", "joints_rad"):
            self.assertIsNone(data[field])
        self.assertIsNotNone(self.control.frame)
        self.conn.is_connected = False
        self.assertEqual(self.request(path), {"connected": False})
        self.assertFalse(self.sport.mock_calls)

    def test_navigation_routes_are_isolated(self):
        for route in ("/kinematic-test", "/kinematic.js", "/api/lab", "/api/lab/nav2", "/api/lab/episode"):
            self.request(route, expected=404)
        self.request("/api/lab", {"op":"join"}, expected=404)
        self.request("/api/control", {"op":"launch"}, Origin="http://other", expected=403)
        self.assertEqual(self.request("/api/state")["active"], False)
        self.assertFalse(self.sport.mock_calls)

    def test_no_implicit_authority_or_replay(self):
        self.request("/live/enable", {}, expected=409)
        self.frame()
        self.request("/live/enable", {"seat_only": "false"}, expected=400)
        self.request("/live/enable", {}, Origin="http://other", expected=403)
        self.request("/live/api/command/stand-down", {}, expected=403)
        self.enable()
        self.request("/live/enable", {}, expected=409)
        self.request("/live/api/command/stand-down", {}, expected=409, **{"X-AS2-Time": "1"})
        self.request("/live/api/command/stand-down", {}, expected=403, **{"X-AS2-Lease": "wrong"})
        self.request("/live/api/command/front-flip", {}, expected=404)
        self.http("/live/disable", {})
        self.request("/live/api/command/stand-down", {}, expected=403)
        self.assertFalse(self.sport.mock_calls)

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
            result = self.request(path + name, {})
            self.assertTrue(result["acknowledged"])
            self.assertFalse(result["confirmed"])
            self.sport.Euler.assert_called_with(*expected)
            self.frame(15)
        self.assertEqual(self.sport.Euler.call_count, 3)
        self.sport.BalanceStand.assert_not_called()
        self.sport.Move.assert_not_called()
        self.sport.BodyPosition.assert_not_called()

    def test_continuous_attitude_levels_are_absolute_and_bounded(self):
        page = self.request("/real").decode()
        configs = json.loads(unescape(page.split('data-poses="')[1].split('"')[0]))
        self.assertEqual(configs, {
            "fine": {"step": 1, "limit": 8, "interval": 70},
            "normal": {"step": 3, "limit": 12, "interval": 50},
            "brisk": {"step": 4, "limit": 16, "interval": 45},
        })
        for key in configs:
            self.assertIn(f'id="pose-{key}"', page)
        self.enable()
        self.sport.Euler.return_value = 0
        levels = [(-1, 0), (-2, 1), (-8, 8), (0, 8), (8, -8), (-12, 12), (-16, 16), (16, -16), (0, 0)]
        for pitch, yaw in levels:
            data = self.request("/live/attitude", {"pitch": pitch, "yaw": yaw})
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
        self.request(path, valid, expected=403)
        self.enable()
        for bad in ([], {}, {"pitch": 0}, dict(valid, roll=0), dict(valid, yaw=17),
                    dict(valid, pitch=-17), dict(valid, yaw=True), dict(valid, yaw=0.5)):
            self.request(path, bad, expected=400)
        self.request(path, valid, expected=403, **{"X-AS2-Input-Epoch": "5"})
        self.request(path, valid, expected=409, **{"X-AS2-Time": "0"})
        self.frame(23)
        self.request(path, valid, expected=409)
        self.frame(15, progress=1)
        self.request(path, valid, expected=409)
        self.frame(15)
        self.control.received -= MAX_AGE + 0.1
        self.request(path, valid, expected=403)
        self.sport.Euler.assert_not_called()

    def test_attitude_rejects_conflicts_stale_input_and_non_euler_modes(self):
        self.enable()
        path = "/live/api/command/"
        for bad in ("roll-right+roll-left", "pitch-up+pitch-up", "yaw-left+forward", "roll-left+raise-body"):
            self.request(path + bad, {}, expected=404)
        combo = path + "pitch-down+yaw-left"
        self.request(combo, {}, expected=403, **{"X-AS2-Input-Epoch":"123"})
        self.request(combo, {}, expected=409, **{"X-AS2-Time":"0"})
        self.frame(13)
        self.request(combo, {}, expected=409)
        self.request(path + "euler-neutral", {}, expected=409)
        self.frame(15, progress=1)
        self.request(combo, {}, expected=409)
        self.assertFalse(self.sport.mock_calls)

    def test_live_page_and_commands_exclude_body_translation_and_roll(self):
        page = self.request("/real").decode()
        self.assertNotIn('id="position"', page)
        self.assertNotIn("机身平移（实验性）", page)
        self.assertIn('data-keys="KeyQ KeyE KeyJ KeyL KeyU KeyO"', page)
        self.frame()
        self.request("/live/enable", {"position": True}, expected=400)
        self.enable()
        status = self.live_status()
        self.assertNotIn("position_error", status)
        for name in ("body-forward", "body-back", "body-left", "body-right",
                     "roll-left", "roll-right", "roll-left+pitch-up+yaw-right"):
            self.assertNotIn(name, status["allowed"])
            self.request("/live/api/command/" + name, {}, expected=404)
        self.assertFalse(self.sport.mock_calls)

    def shortcut(self, method, data=None, *, expected=200, **headers):
        headers.setdefault("X-AS2-Confirm", method)
        if isinstance(data, bytes):
            headers["Content-Type"] = "application/octet-stream"
        payload = {} if data is None else data
        return self.request("/live/api/shortcut/" + method, payload, expected=expected, **headers)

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
        voice.update(PlayStream=1003, PlayWavFile=1009, GetVuiMode=1007, SetVuiMode=1008, GetWakeupName=1011,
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
                topic, packet = conn.sent.pop()
                self.assertEqual(topic, "rt/api/sport/request" if method in sport else "rt/api/voice/request")
                self.assertEqual(packet["header"]["identity"]["api_id"],
                                 SPORT[method][0] if method in sport else voice[method])
                value = json.loads(packet["parameter"])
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
                    self.assertEqual(value["speaker_id"], 0)
                    self.assertEqual(value["text"], "你好" * 52)
                self.assertFalse(conn.sent)

    def test_shortcut_guards_and_no_fallback(self):
        self.control.key_sport = sport = Mock()
        self.control.audio = audio = Mock()
        self.shortcut("Dance1", expected=403)
        self.enable()
        self.shortcut("FrontFlip", expected=403, **{"X-AS2-Confirm": ""})
        self.shortcut("FrontFlip", expected=403, **{"X-AS2-Input-Epoch": "9"})
        self.shortcut("FrontFlip", expected=409, **{"X-AS2-Time": "1"})
        self.shortcut("Move", expected=404)
        self.shortcut("CallApi", expected=404)
        self.shortcut("SwitchJoystick", {"enabled": True}, expected=400)
        self.shortcut("SetVolume", {"volume": 101}, expected=400)
        self.shortcut("PlayStream", {"samples":480001}, expected=400)
        self.shortcut("PlayWavFile", {"path": "/test/../a.wav"}, expected=400)
        self.shortcut("LedControl", {"r": 0, "g": 0, "b": -1}, expected=400)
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
            self.request("/live/api/command/stop", {})
            self.stop.StopMove.assert_called_once()
            return 0

        self.control.key_sport.Dance2.side_effect = while_running
        self.shortcut("Dance2")
        self.assertIsNone(self.control.running_key)

    def test_sit_and_exit_require_matching_live_posture(self):
        self.enable()
        sit = "/live/api/command/sit"
        rise = "/live/api/command/exit-sit"
        self.sport.Sit.side_effect = lambda enter: self.frame(23 if enter else 3) or 0
        self.request(rise, {}, expected=409)
        self.frame(1)
        self.request(sit, {}, expected=409)
        self.frame(3, progress=1)
        self.request(sit, {}, expected=409)
        self.sport.Sit.assert_not_called()
        self.frame(3)
        data = self.request(sit, {})
        self.assertTrue(data["confirmed"])
        self.assertCountEqual(data["allowed"], ["stop", "exit-sit"])
        self.sport.Sit.assert_called_once_with(True)
        self.request(sit, {}, expected=409)
        self.request("/live/api/command/stand-down", {}, expected=409)
        data = self.request(rise, {})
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
                self.assertEqual(payload["kind"], "exit")
                self.assertEqual(payload["mode"], mode)
                target = getattr(self.sport, method)
                target.reset_mock()
                target.return_value = 0
                self.request("/live/escape", payload)
                self.request("/live/escape", payload, expected=403)
                target.assert_called_once_with(*args)
                self.stop.StopMove.assert_not_called()
                resumed = self.control.snapshot(self.lease)
                self.assertTrue(resumed["armed"])
                self.assertEqual(resumed["input_epoch"], 1)
                self.request("/live/escape", payload, expected=409, **{"X-AS2-Input-Epoch":"1"})
                self.http("/live/disable", {})

    def test_esc_does_not_reinterpret_stale_locked_or_transitional_input(self):
        self.enable()
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.request("/live/escape", key, expected=403, **{"X-AS2-Lease": "other"})
        self.request("/live/escape", key, expected=403, **{"X-AS2-Input-Epoch": "2"})
        self.request("/live/escape", key, expected=409, **{"X-AS2-Time": "1"})
        self.request("/live/escape", {"mode":23}, expected=400)
        self.frame(6)
        self.frame(23)
        self.request("/live/escape", key, expected=409)
        for mode in (0, 1, 2, 10, 11, 12, 19, 24, 26):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        for mode in (3, 4, 5, 50):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "stop")
        self.frame(23, progress=0.4)
        self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        self.request("/live/escape", key, expected=409)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.control.received -= MAX_AGE + 0.1
        self.request("/live/escape", key, expected=403)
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
        result = self.request("/live/api/command/sit", {})
        self.assertTrue(result["confirmed"])
        status = self.control.snapshot(self.lease)
        self.assertEqual(status["state"]["sit_phase"], "held")
        self.assertEqual(status["state"]["process_state"], 1)
        self.assertEqual(status["allowed"], ["stop"])
        self.assertFalse(self.control.motion_busy())
        self.sport.Sit.assert_called_once_with(True)
        self.sport.GetState.assert_not_called()
        self.request("/live/api/command/exit-sit", {}, expected=409)
        self.request("/live/api/command/stand-up", {}, expected=409)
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
        for i in range(44):
            clock.return_value = 10 + .05 * i
            self.seat_frame(i)
        result = self.request("/live/enable", {"seat_only": True})
        self.lease = result["lease"]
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
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        self.assertFalse(self.control.snapshot(self.lease)["check_sit"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_seated_hold_rejects_conflicting_query_or_stale_imu(self, clock):
        key = self.enable_seated(clock)
        for name, flag in (("NORMAL_WALK", "1"), ("SIT", "2"), (None, "1")):
            self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name=name, process_state=flag))
            self.request("/live/escape", key, expected=409)
        clock.return_value += .3
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.request("/live/escape", key, expected=409)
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
        self.request("/live/enable", {"seat_only":True}, expected=409)
        self.control.pose_since -= 3
        self.request("/live/enable", {}, expected=409)
        data = self.request("/live/enable", {"seat_only":True})
        self.lease = data["lease"]
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["seat_only"])
        self.assertEqual(status["allowed"], ["stop"])
        key = status["escape"]
        self.assertEqual(key["kind"], "exit")
        self.request("/live/api/command/stand-up", {}, expected=403)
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
        self.request("/live/api/command/stop", {}, expected=502)
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.request("/live/escape", key, expected=409, **{"X-AS2-Input-Epoch":str(status["input_epoch"])})
        self.sport.Sit.assert_not_called()

    def test_lowstate_has_independent_freshness_and_no_control_authority(self):
        initial = self.live_status()
        self.assertEqual(initial["lowstate"]["frames"], 0)
        self.assertIsNone(initial["lowstate"]["age_ms"])
        packet = {"data": {"imu_state": {"rpy": [0, 0, 0], "quaternion": [1, 0, 0, 0]},
                           "motor_state": [{"q": 0.1}] * 35}}
        self.low_callback(packet)
        data = self.live_status()
        self.assertEqual(data["sport_frames"], 0)
        self.assertTrue(data["lowstate"]["fresh"])
        self.assertEqual(data["lowstate"]["rpy_deg"], [0, 0, 0])
        self.assertEqual(data["lowstate"]["joint_positions"], 12)
        self.assertEqual(data["lowstate"]["joints_rad"], [m["q"] for m in packet["data"]["motor_state"][:12]])
        self.request("/live/enable", {}, expected=409)
        with self.control.guard:
            self.control.low_received -= LOWSTATE_MAX_AGE + .1
        self.enable()
        stale = self.live_status()["lowstate"]
        self.assertEqual(stale["frames"], 1)
        self.assertFalse(stale["fresh"])
        self.assertIsNone(stale["rpy_deg"])
        self.assertIsNone(stale["joint_positions"])
        self.assertIsNone(stale["joints_rad"])
        with self.control.guard:
            self.control.received -= MAX_AGE + .1
        self.low_callback(packet)
        data = self.live_status()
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
        low = self.live_status()["lowstate"]
        self.assertEqual(low["joint_positions"], 1)
        self.assertIsNone(low["rpy_deg"])
        self.app.session.close()
        self.assertEqual(self.conn.subscribe.return_value.call_count, 2)

    def test_zero_sensor_frame_retains_fsm_and_pauses_without_releasing_owner(self):
        self.enable()
        packet = dict(mode=0, progress=0, stamp=dict(sec=0, nanosec=0),
                      imu_state=dict(rpy=[0, 0, 0], quaternion=[0, 0, 0, 0], accelerometer=[0, 0, 0]))
        self.callback({"data": packet})
        data = self.live_status()
        self.assertFalse(data["armed"])
        self.assertEqual(data["state"]["fsm_id"], 0)
        self.assertIsNone(data["state"]["rpy_deg"])
        self.assertIn("全为零", data["warning"])
        self.assertTrue(data["paused"])
        self.assertEqual(data["input_reason"], "invalid")
        self.request("/live/api/command/recovery-stand", {}, expected=403, **{"X-AS2-Input-Epoch":"1"})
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
        self.request("/live/api/command/stand-down", {}, expected=403)
        self.enable()
        self.control.until -= LEASE
        self.request("/live/api/command/stand-down", {}, expected=403)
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
        result = self.request("/live/api/command/speed-low", {})
        self.assertFalse(result["confirmed"])
        self.sport.StandDown.side_effect = lambda: self.frame(1) or 0
        result = self.request("/live/api/command/stand-down", {})
        self.assertTrue(result["confirmed"])
        self.sport.StandDown.assert_called_once_with()
        self.request("/live/api/command/stand-down", {}, expected=409)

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

    def test_delayed_move_loop_only_dispatches_latest_direction_and_drops_released_input(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        token = "delayed-loop"
        self.jog_forward("start", token)
        for i, direction in enumerate(("left", "right", "forward+turn-left"), 1):
            self.request("/live/steer", dict(token=token, revision=i, direction=direction))
        self.sport.Move.assert_not_called()
        loop.call_soon_threadsafe.assert_called_once()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_called_once_with(.12, 0, .25)
        timing = self.control.snapshot()["timing"]
        self.assertGreaterEqual(timing["move_merged"], 3)
        self.assertIsNotNone(timing["move_wait_ms"])
        self.request("/live/steer", dict(token=token,revision=4,direction="right"))
        self.jog_forward("stop", token)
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
        transport.loop.call_soon_threadsafe(lambda: (stalled.set(), resume.wait(2)))
        try:
            self.assertTrue(stalled.wait(1))
            self.jog_forward("start", token)
            time.sleep(.11)
            self.request("/live/steer", dict(token=token, revision=1, direction="right"))
            self.assertFalse(sent.is_set())
        finally:
            resume.set()
        self.assertTrue(sent.wait(.3))
        self.jog_forward("stop", token)
        self.assertTrue(transport.on_loop)
        for topic, packet in transport.sent:
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1008)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": -.08, "z": 0})
        self.assertGreaterEqual(control.snapshot()["timing"]["move_merged"], 1)

    def test_stale_sport_feedback_cancels_callback_already_in_sdk_loop(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        self.jog_forward("start", "delayed-start")
        with self.control.guard:
            self.control.received -= MAX_AGE + .1
        self.frame()
        loop.call_soon_threadsafe.call_args.args[0]()
        self.sport.Move.assert_not_called()
        self.assertIsNone(self.control._current)

    def test_steer_keeps_speed_and_token_until_stop(self):
        self.enable()
        token = "steer-live-key"
        path = "/live/api/jog/forward"
        self.request(path, dict(token=token, phase="start", profile="normal"))
        self.sport.Move.assert_called_with(.30, 0, 0)
        self.request(path, dict(token=token, phase="renew", profile="brisk"), expected=400)
        self.jog_forward("renew", token)
        steps = [("right", (0, -.16, 0)), ("forward+turn-left", (.30, 0, .55)), ("forward", (.30, 0, 0))]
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
        self.assertIn(self.http(path, dict(token=token, phase="stop"))[0], (200, 202))
        self.wait_for_stop()
        self.request("/live/steer", dict(data, revision=4), expected=409)
        self.sport.SpeedLevel.assert_not_called()

    def test_jog_combination_and_speed_allowlists(self):
        from as2_control import DRIVE_SPEEDS
        self.enable()
        path = "/live/api/jog/"
        diagonal = path + "back+right+turn-right"
        invalid = ("forward+back", "left+right", "turn-left+turn-right", "left+left", "forward+sit")
        for bad in invalid:
            self.request(path + bad, dict(phase="start", token="invalid-key"), expected=404)
        for bad in (1, None, {}, [1, 2, 3], "turbo"):
            self.request(diagonal, dict(token="speed-brisk", phase="tap", profile=bad), expected=400)
        self.sport.Move.assert_not_called()
        for name, (x, y, z) in DRIVE_SPEEDS.items():
            jogs = self.control.jog_profiles[name]
            self.assertEqual(len(jogs), 26)
            for vx, vy, yaw in jogs.values():
                self.assertLessEqual((vx / x)**2 + (vy / y)**2, 1.000001)
                self.assertLessEqual(abs(yaw), z)
        for profile, x, y, z in (({}, .12, .08, .25), ({"profile":"brisk"}, .48, .24, .85)):
            token = "speed-" + profile.get("profile", "default")
            self.request(diagonal, dict(token=token, phase="start", **profile))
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
        self.request("/live/steer", data, expected=403, **{"X-AS2-Lease":"other"})
        self.request("/live/steer", data, expected=403, **{"X-AS2-Input-Epoch":"9"})
        self.request("/live/steer", data, expected=409, **{"X-AS2-Time":"0"})
        self.request("/live/steer", dict(data, token="other-key"), expected=409)
        self.request("/live/steer", dict(data, direction="stand-up"), expected=409)
        self.request("/live/steer", dict(data, revision=True), expected=400)
        with self.control._motion:
            self.control._current.expires = time.monotonic() - 1
        self.request("/live/steer", data, expected=409)
        self.assertTrue(all(c.args == (.12,0,0) for c in self.sport.Move.call_args_list))

    def test_jog_stops_on_stale_state(self):
        self.enable()
        token = "test-move"
        result = self.jog_forward("start", token)
        self.assertFalse(result["confirmed"])
        self.sport.Move.assert_called_once()
        with self.control.guard:
            self.control.received -= MAX_AGE
        self.wait_for_stop()
        self.jog_forward("renew", token, expected=403)
        paused = self.live_status()
        self.assertTrue(paused["paused"])
        self.assertFalse(paused["armed"])
        self.assertNotIn("forward", paused["allowed"])
        self.request("/live/api/command/speed-low", {}, expected=403)
        self.request("/live/enable", {}, expected=409)
        self.frame()
        recovered = self.live_status()
        self.assertTrue(recovered["armed"])
        self.assertFalse(recovered["paused"])
        self.assertEqual(recovered["input_epoch"], 1)
        self.jog_forward("start", "delayed123", expected=403)
        self.request("/live/api/command/speed-low", {}, expected=403)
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
                self.assertEqual(status["timing"]["sport_gap_ms"], 1300)
                self.assertEqual(status["timing"]["sport_interruptions"], count)
                self.assertEqual(status["timing"]["reduced"], count == 2)
                self.assertTrue(status["armed"])
                self.assertEqual(status["input_epoch"], count)
            self.assertFalse(self.sport.mock_calls)

    def test_heartbeat_failure_is_distinct_from_a_sport_gap(self):
        self.enable()
        self.conn.datachannel.pub_sub.connection_lost_reason = "no heartbeat response from robot for 8.0s"
        self.conn.is_connected = False
        status = self.live_status()
        self.assertFalse(status["connected"] or status["armed"] or status["paused"])
        self.assertIn("心跳超时", status["warning"])
        self.assertIsNone(self.control.owner)

    def test_gap_between_polls_cannot_restart_held_motion(self):
        self.enable()
        self.jog_forward("start", "held-key1")
        with self.control.guard:
            self.control.received -= MAX_AGE + .05
        self.frame()
        self.wait_for_stop()
        self.sport.Move.assert_called_once()
        self.assertTrue(self.live_status()["armed"])
        self.jog_forward("renew", "held-key1", expected=403)

    @patch("as2_live.monotonic")
    def test_long_frame_gap_keeps_polling_owner_but_invalidates_input(self, clock):
        clock.return_value = 10
        self.enable()
        for seconds in range(1, 12):
            clock.return_value = 10 + seconds
            status = self.live_status()
            self.assertTrue(status["connected"] and status["paused"])
            self.assertFalse(status["armed"])
            self.assertEqual(status["age_ms"], seconds * 1000)
            self.assertEqual(status["input_epoch"], 1)
            self.assertNotIn("forward", status["allowed"])
        until = self.control.until
        clock.return_value += .1
        other = self.live_status(**{"X-AS2-Lease":"other"})
        self.assertFalse(other["paused"] or other["armed"])
        self.assertEqual(self.control.until, until)
        self.frame()
        self.assertTrue(self.live_status()["armed"])
        self.request("/live/api/command/speed-low", {}, expected=403)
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
        self.request("/live/api/command/speed-low", {}, expected=403, **{"X-AS2-Input-Epoch":"1"})
        resumed = self.live_status()
        self.assertTrue(resumed["armed"])
        self.assertEqual(resumed["input_epoch"], 1)
        self.assertEqual(resumed["input_reason"], "heartbeat")
        self.request("/live/api/command/speed-low", {}, expected=403)
        self.assertFalse(self.sport.mock_calls)

    def test_pause_retires_motion_reserves_owner_and_ignores_duplicate_pause(self):
        self.enable()
        self.jog_forward("start", "old-hold")
        self.http("/live/pause", {}, **{"X-AS2-Lease":"other"})
        self.assertEqual(self.control.input_epoch, 0)
        self.http("/live/pause", {})
        self.assertIsNone(self.control._current)
        passive = self.live_status(**{"X-AS2-Background":"1"})
        self.assertTrue(passive["paused"])
        self.assertEqual(passive["allowed"], ["stop"])
        self.assertEqual(self.control.until, 0)
        self.jog_forward("start", "late-key", expected=403)
        self.wait_for_stop()
        self.frame()
        status = self.live_status(**{"X-AS2-Reset-Input":"1"})
        self.assertTrue(status["armed"])
        self.assertEqual(status["input_epoch"], 1)
        self.jog_forward("renew", "old-hold", expected=403)
        self.jog_forward("start", "new-hold", **{"X-AS2-Input-Epoch":"1"})
        self.http("/live/pause", {})
        self.assertEqual(self.control._current.token, "new-hold")
        self.http("/live/disable", {})

    def test_resume_repeats_lost_blur_and_does_not_undo_explicit_lock(self):
        self.enable()
        status = self.live_status(**{"X-AS2-Reset-Input":"1"})
        self.assertEqual(status["input_epoch"], 1)
        self.assertEqual(status["input_reason"], "focus")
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
            self.assertFalse(data["acknowledged"])
            self.assertTrue(data["stop_pending"])
            self.assertTrue(entered.wait(1))
            job = self.control._stop_job
            self.request("/live/api/command/stop", {}, expected=202)
            self.frame()
            pending = self.live_status()
            self.assertTrue(pending["armed"] and pending["stop_pending"])
            self.assertEqual(pending["warning"], "正在停止移动")
            self.assertIsNone(self.control._current)
            self.stop.SetTimeout.assert_called_with(1.0)
            self.assertEqual(pending["allowed"], ["stop"])
            fresh = {"X-AS2-Input-Epoch":str(pending["input_epoch"])}
            self.jog_forward("start", "second-key", expected=409, **fresh)
            self.request("/live/api/command/sit", {}, expected=409, **fresh)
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
            reply = self.request("/live/api/command/stop", {})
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
        result = self.request("/live/api/command/stop", {}, expected=502)
        self.assertFalse(result["acknowledged"])
        self.stop.SetTimeout.assert_called_with(1.0)
        status = self.control.snapshot(self.lease)
        self.assertIn("停止移动尚未确认", status["warning"])
        self.assertEqual(status["allowed"], ["stop"])
        self.stop.StopMove.return_value = 0
        self.assertTrue(self.request("/live/api/command/stop", {})["acknowledged"])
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
            self.request("/live/api/command/stop", {}, expected=502)
            self.assertTrue(self.live_status()["stop_failed"])
            self.assertTrue(done.wait(1))
        self.assertEqual(self.stop.StopMove.call_count, 2)
        self.sport.Move.assert_not_called()

    def test_lock_retires_jog_and_stop_is_always_available(self):
        self.enable()
        self.jog_forward("start", "running123")
        self.http("/live/disable", {})
        self.lease = ""
        self.request("/live/api/command/stop", {})
        self.assertTrue(self.stop.StopMove.called)
        self.jog_forward("start", "running123", expected=403)

    @patch("as2_live.service_summary", return_value="ai_sport 运行中")
    def test_attitude_from_http_through_real_sdk_serialization(self, summary):
        self.app.session.close()
        self.conn.loop = background_loop()
        self.conn.next_request_id.return_value = 42
        self.conn.request = AsyncMock(return_value={"data": {"header": {
            "identity": {"id": 42, "api_id": 1007}, "status": {"code": 0}}}})
        with patch("webrtc_server.VideoClient"), patch("as2_live.SportClient") as diagnostic:
            diagnostic.return_value.GetState.return_value = (3104, None)
            self.app.session.attach(self.conn)
            self.bind_callbacks()
            self.enable()
            self.conn.request.assert_not_called()
            result = self.request("/live/attitude", {"pitch": -2, "yaw": 5})
            self.assertFalse(result["confirmed"])
            self.conn.request.assert_awaited_once()
            topic, packet, timeout = self.conn.request.await_args.args
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1007)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": -.02, "z": .05})
            self.assertAlmostEqual(timeout, MAX_AGE)
            self.conn.publish_request_noreply.assert_not_called()

    def test_browser_session_single_owner_and_cleanup(self):
        from simple_websocket import Client
        class LocalClient(Client):
            def handshake(self):
                # simple-websocket omits the non-default port from Host.
                self.host += f":{self.port}"
                super().handshake()
        self.app.session.close()
        url = self.origin.replace("http:", "ws:") + "/rtc"
        with patch("browser_rtc.answer", return_value=dict(ip=self.conn.ip, answer={})):
            ws = LocalClient.connect(url, headers={"Origin": self.origin})
            try:
                ws.send("{}")
                self.assertEqual(json.loads(ws.receive(2))["ip"], self.conn.ip)
                ws.send('{"challenge":"test"}')
                self.assertIn("response", json.loads(ws.receive(2)))
                ws.send('{"validated":true}')
                self.assertTrue(json.loads(ws.receive(2))["connected"])
                self.assertFalse(self.live_status()["armed"])
                second = LocalClient.connect(url, headers={"Origin": self.origin})
                self.assertIn("error", json.loads(second.receive(2)))
                self.assertTrue(self.live_status()["connected"])
            finally:
                ws.close()
            for _ in range(50):
                if not self.live_status()["connected"]:
                    return
                time.sleep(.02)
            self.fail("session remained connected")
