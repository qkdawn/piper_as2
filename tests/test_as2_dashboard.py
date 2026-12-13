"""End-to-end loopback tests with fake WebRTC transport, no robot connection."""
from http.client import HTTPConnection
from html import unescape
import json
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

    def enable(self):
        self.frame()
        code, data = self.http("/live/enable", {})
        self.assertEqual(code, 200)
        self.lease = data["lease"]

    def test_experiment_modes_share_navigation_and_keep_all_controls(self):
        from html.parser import HTMLParser

        class Controls(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids, self.keys, self.ops, self.links = [], set(), set(), set()

            def handle_starttag(self, tag, attrs):
                props = dict(attrs)
                if "id" in props:
                    self.ids.append(props["id"])
                for attr, values in [("data-key", self.keys), ("data-op", self.ops), ("href", self.links)]:
                    if attr in props:
                        values.add(props[attr])

        for path in ("/simulation", "/lab", "/simulation?mode=mujoco"):
            with self.subTest(path=path):
                status, body = self.http(path)
                self.assertEqual(status, 200)
                ui = Controls()
                ui.feed(body.decode())
                self.assertEqual(len(ui.ids), len(set(ui.ids)))
                self.assertIn("/simulation?mode=mujoco", ui.links)
                self.assertIn("/pointcloud", ui.links)
                if "mujoco" in path:
                    self.assertIn("/simulation#nav", ui.links)
                    self.assertEqual(ui.ops, set("start resume slow pause step reset stop".split()))
                    self.assertTrue({"robot", "trace", "jointFeedback", "viewpoint", "markers"} <= set(ui.ids))
                    self.assertNotIn("launch", ui.ids)
                else:
                    self.assertEqual(ui.keys, set("QWEASD"))
                    expected = ("manual auto experiment restart power launch pace gait stand down brake "
                                "capture recent replay play segment seek leave rebuild goal yaw plan go cancel "
                                "map world swapView flat space lens pick pan box plus minus fit layers clear "
                                "showLaser showGlobal showLocal showTrail showCloud showFeedback angles "
                                "speed spin travel sigma contacts clock")
                    self.assertFalse(set(expected.split()) - set(ui.ids))
                    self.assertFalse(ui.ops)
        self.assertIsNone(self.app.navigation.worker)
        self.assertIsNone(self.app.simulation.process)

    def test_pages_and_strict_simulation_separation(self):
        for path in ["/", "/real", "/live.js", "/dashboard.css", "/assets/as2-camera.js", "/pointcloud",
                     "/pointcloud/viewer", "/assets/as2.js", "/viewer.js", "/cloud"]:
            self.assertEqual(self.http(path)[0], 200, path)
        self.assertNotIn(b'id="live"', self.http("/")[1])
        real = self.http("/real")[1]
        self.assertNotIn(b'rail-folded', real)
        self.assertRegex(real, b'class="platform-logo"[^>]+title="Unitree AS2"')
        for slot, child in (("drive-tools-slot", "control-header-actions"),
                            ("drive-state", "device-status"), ("keyboard-tray", "keyboard-scroll")):
            self.assertRegex(real, f'id="{slot}"><[a-z]+ class="{child}"'.encode())
            self.assertEqual(real.count(f'class="{child}"'.encode()), 1)
        self.assertRegex(real, b'id="rail-toggle"[^>]*aria-expanded="true"')
        for path in ("/drive.css", "/drive.js", "/drive-twin.js", "/drive-sticks.js"):
            self.assertEqual(self.http(path)[0], 200, path)
        for element in (b'id="drive-stage"', b'id="stick-toggle"', b'id="rig-view"', b'id="sdk-panel"'):
            self.assertEqual(real.count(element), 1)
        self.assertNotIn(b'/preview/', real)
        self.assertNotIn(b'/drive-sticks.js', self.http("/simulation")[1])
        for metric in (b'sport-rate', b'low-rate', b'joint-count', b'sport-interruptions'):
            self.assertEqual(real.count(b'id="' + metric + b'"'), 1)
        for removed in (b'id="sensor-status"', b'id="camera-timing"', b'id="camera-metrics"'):
            self.assertNotIn(removed, real)
        for element in (b'id="live"', b'id="camera-frame"', b'id="device-controls"', b'/assets/as2-camera.js'):
            self.assertEqual(real.count(element), 1)
        self.assertNotIn(b'id="camera-frame"', self.http("/simulation")[1])
        self.assertEqual(self.http("/camera")[0], 302)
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
        with patch("dashboard.body_snapshots", side_effect=AssertionError("unexpected diagnostic read")):
            self.assertEqual(set(self.http('/api/overview')[1]), {'recordings', 'sensors'})
            self.assertIsNone(self.http('/api/overview/live')[1]['mode'])
        pages = [home, sensor_page(False).decode(), sensor_page(True).decode()]
        for html in pages:
            self.assertNotIn('id="snapshot"', html)
            self.assertNotIn('机身快照', html)
        pages.extend(self.http(url)[1].decode() for url in ('/simulation', '/real', '/pointcloud', '/lab'))
        for html in pages:
            nav = html.split('<nav aria-label="平台导航">')[1].split('</nav>')[0]
            self.assertEqual(nav.count('aria-current="page"'), 1)
            self.assertEqual(nav.count('<a href='), 6)
            self.assertNotIn('前置相机', nav)
            self.assertNotIn('导航与遥操作', nav)
            if html in pages[1:3]:
                self.assertNotIn("只读", html)
                self.assertIn('href="http://127.0.0.1:8765/real"', nav)
                self.assertIn('href="http://127.0.0.1:8765/simulation"', nav)
            for title in ('工作台', '真机控制', '感知采集', '地图导航', '仿真实验', '数据中心'):
                self.assertEqual(nav.count(title + '</a>'), 1)
            self.assertIn('?replay=latest', nav)
            self.assertNotIn('<!--TWIN-->', html)
        self.assertFalse(self.sport.mock_calls)

    def test_capture_workspace_and_shared_routes(self):
        from as2_platform import sensor_page
        for path in ("/workspace.css", "/workspace.js"):
            self.assertEqual(self.http(path)[0], 200)
        capture = sensor_page(False).decode()
        library = sensor_page(True).decode()
        self.assertNotIn('id="captureDesk"', library)
        self.assertNotIn('id="showLibrary"', capture)
        self.assertIn('class="platform sensors-page capture"', capture)
        self.assertIn('class="platform sensors-page replay"', library)
        for key in ("cloud", "camera", "robot"):
            self.assertEqual(capture.count(f'data-view="{key}"'), 1)
        for key in ("source", "connect", "record", "finish", "recTopics", "inspector", "cloud", "video", "twin"):
            self.assertEqual(capture.count(f'id="{key}"'), 1)
        for source in ("wifi", "wired", "rtc", "bridge"):
            self.assertIn(f'value="{source}"', capture)
        self.assertIn('id="showLibrary"', library)
        self.assertIn('/?replay=latest#library', capture)
        self.assertIn('/?replay=latest#map', library)
        self.assertNotIn('<!--MODE-->', capture + library)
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
        self.frame()
        self.low_callback({"data": {"motor_state": [{"q": 0.12}] * 12}})
        path = "/api/overview/live"
        data = self.http(path)[1]
        self.assertEqual(data["mode"], 3)
        self.assertEqual(data["joints_rad"], [0.12] * 12)
        self.control.received -= MAX_AGE + 1
        self.control.low_received -= LOWSTATE_MAX_AGE + 1
        data = self.http(path)[1]
        for field in ("mode", "age_ms", "rpy_deg", "joints_rad"):
            self.assertIsNone(data[field])
        self.assertIsNotNone(self.control.frame)
        self.conn.is_connected = False
        self.assertEqual(self.http(path)[1], {"connected": False})
        self.assertFalse(self.sport.mock_calls)

    def test_map_workspace_belongs_to_local_replay_only(self):
        from as2_platform import sensor_page
        page = sensor_page(True).decode()
        self.assertIn('<button id="showMap" aria-controls="walkPanel"', page)
        self.assertIn('<button id="showRecording" aria-controls="recordingPanel"', page)
        for name in ("libraryTemplate", "playbackTemplate", "resourceSearch", "replayDiagnostics"):
            self.assertEqual(page.count(f'id="{name}"'), 1)
            self.assertNotIn(f'id="{name}"'.encode(), sensor_page(False))
        self.assertIn('id="walkPanel" hidden', page)
        self.assertNotIn('<iframe', page)
        for other in (sensor_page(False), self.http("/simulation")[1]):
            self.assertNotIn(b'walkPanel', other)
            self.assertNotIn('真实地图'.encode(), other)
        self.assertEqual(self.http("/walk")[0], 302)
        self.assertFalse(self.http('/api/state')[1]['active'])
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
            code, result = self.http(path + name, {})
            self.assertEqual(code, 200, result)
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
        for key in configs:
            self.assertIn(f'id="pose-{key}"', page)
        self.enable()
        self.sport.Euler.return_value = 0
        levels = [(-1, 0), (-2, 1), (-8, 8), (0, 8), (8, -8), (-12, 12), (-16, 16), (16, -16), (0, 0)]
        for pitch, yaw in levels:
            code, data = self.http("/live/attitude", {"pitch": pitch, "yaw": yaw})
            self.assertEqual(code, 200, data)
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
        self.assertEqual(self.http(path, valid)[0], 403)
        self.enable()
        for bad in ([], {}, {"pitch": 0}, dict(valid, roll=0), dict(valid, yaw=17),
                    dict(valid, pitch=-17), dict(valid, yaw=True), dict(valid, yaw=0.5)):
            self.assertEqual(self.http(path, bad)[0], 400)
        self.assertEqual(self.http(path, valid, **{"X-AS2-Input-Epoch": "5"})[0], 403)
        self.assertEqual(self.http(path, valid, **{"X-AS2-Time": "0"})[0], 409)
        self.frame(23)
        self.assertEqual(self.http(path, valid)[0], 409)
        self.frame(15, progress=1)
        self.assertEqual(self.http(path, valid)[0], 409)
        self.frame(15)
        self.control.received -= MAX_AGE + 0.1
        self.assertEqual(self.http(path, valid)[0], 403)
        self.sport.Euler.assert_not_called()

    def test_attitude_rejects_conflicts_stale_input_and_non_euler_modes(self):
        self.enable()
        path = "/live/api/command/"
        for bad in ("roll-right+roll-left", "pitch-up+pitch-up", "yaw-left+forward", "roll-left+raise-body"):
            self.assertEqual(self.http(path + bad, {})[0], 404)
        combo = path + "pitch-down+yaw-left"
        self.assertEqual(self.http(combo, {}, **{"X-AS2-Input-Epoch":"123"})[0], 403)
        self.assertEqual(self.http(combo, {}, **{"X-AS2-Time":"0"})[0], 409)
        self.frame(13)
        self.assertEqual(self.http(combo, {})[0], 409)
        self.assertEqual(self.http(path + "euler-neutral", {})[0], 409)
        self.frame(15, progress=1)
        self.assertEqual(self.http(combo, {})[0], 409)
        self.assertFalse(self.sport.mock_calls)

    def test_live_page_and_commands_exclude_body_translation_and_roll(self):
        page = self.http("/real")[1].decode()
        self.assertNotIn('id="position"', page)
        self.assertNotIn("机身平移（实验性）", page)
        self.assertIn('data-keys="KeyQ KeyE KeyJ KeyL KeyU KeyO"', page)
        self.frame()
        self.assertEqual(self.http("/live/enable", {"position": True})[0], 400)
        self.enable()
        status = self.http("/live/status", {})[1]
        self.assertNotIn("position_error", status)
        for name in ("body-forward", "body-back", "body-left", "body-right",
                     "roll-left", "roll-right", "roll-left+pitch-up+yaw-right"):
            self.assertNotIn(name, status["allowed"])
            self.assertEqual(self.http("/live/api/command/" + name, {})[0], 404)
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
            self.assertEqual(self.http("/live/api/command/stop", {})[0], 200)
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
        self.assertEqual(self.http(rise, {})[0], 409)
        self.frame(1)
        self.assertEqual(self.http(sit, {})[0], 409)
        self.frame(3, progress=1)
        self.assertEqual(self.http(sit, {})[0], 409)
        self.sport.Sit.assert_not_called()
        self.frame(3)
        code, data = self.http(sit, {})
        self.assertEqual(code, 200)
        self.assertTrue(data["confirmed"])
        self.assertCountEqual(data["allowed"], ["stop", "exit-sit"])
        self.sport.Sit.assert_called_once_with(True)
        self.assertEqual(self.http(sit, {})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-down", {})[0], 409)
        code, data = self.http(rise, {})
        self.assertEqual(code, 200)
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
                self.assertEqual(self.http("/live/escape", payload)[0], 200)
                self.assertEqual(self.http("/live/escape", payload)[0], 403)
                target.assert_called_once_with(*args)
                self.stop.StopMove.assert_not_called()
                resumed = self.control.snapshot(self.lease)
                self.assertTrue(resumed["armed"])
                self.assertEqual(resumed["input_epoch"], 1)
                self.assertEqual(self.http("/live/escape", payload, **{"X-AS2-Input-Epoch":"1"})[0], 409)
                self.http("/live/disable", {})

    def test_esc_does_not_reinterpret_stale_locked_or_transitional_input(self):
        self.enable()
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.assertEqual(self.http("/live/escape", key, **{"X-AS2-Lease": "other"})[0], 403)
        self.assertEqual(self.http("/live/escape", key, **{"X-AS2-Input-Epoch": "2"})[0], 403)
        self.assertEqual(self.http("/live/escape", key, **{"X-AS2-Time": "1"})[0], 409)
        self.assertEqual(self.http("/live/escape", {"mode":23})[0], 400)
        self.frame(6)
        self.frame(23)
        self.assertEqual(self.http("/live/escape", key)[0], 409)
        for mode in (0, 1, 2, 10, 11, 12, 19, 24, 26):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        for mode in (3, 4, 5, 50):
            self.frame(mode)
            self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "stop")
        self.frame(23, progress=0.4)
        self.assertEqual(self.control.snapshot(self.lease)["escape"]["kind"], "lock")
        self.assertEqual(self.http("/live/escape", key)[0], 409)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.control.received -= MAX_AGE + 0.1
        self.assertEqual(self.http("/live/escape", key)[0], 403)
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
        code, result = self.http("/live/api/command/sit", {})
        self.assertEqual(code, 200)
        self.assertTrue(result["confirmed"])
        status = self.control.snapshot(self.lease)
        self.assertEqual(status["state"]["sit_phase"], "held")
        self.assertEqual(status["state"]["process_state"], 1)
        self.assertEqual(status["allowed"], ["stop"])
        self.assertFalse(self.control.motion_busy())
        self.sport.Sit.assert_called_once_with(True)
        self.sport.GetState.assert_not_called()
        self.assertEqual(self.http("/live/api/command/exit-sit", {})[0], 409)
        self.assertEqual(self.http("/live/api/command/stand-up", {})[0], 409)
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        key = status["escape"]
        self.assertEqual(self.http("/live/escape", key)[0], 200)
        self.sport.Sit.assert_called_with(False)
        self.assertEqual(self.http("/live/escape", key)[0], 403)
        after = self.control.snapshot(self.lease)
        self.assertEqual(after["state"]["sit_phase"], "exiting")
        self.assertNotEqual(after["escape"]["kind"], "exit")
        self.assertTrue(after["armed"])
        self.assertEqual(self.sport.Sit.call_count, 2)
        self.sport.Move.assert_not_called()

    @patch("as2_live.monotonic")
    def test_held_sit_rechecks_motion_during_rpc_and_expires_on_gap(self, clock):
        for i in range(44):
            clock.return_value = 10 + .05 * i
            self.seat_frame(i)
        code, result = self.http("/live/enable", {"seat_only": True})
        self.assertEqual(code, 200)
        self.lease = result["lease"]
        key = self.control.snapshot(self.lease)["escape"]
        self.sport.GetState.side_effect = lambda: self.seat_frame(44, speed=.2) or (
            0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.assertEqual(self.http("/live/escape", key)[0], 409)
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        clock.return_value += MAX_AGE + .1
        self.seat_frame(45)
        self.assertEqual(self.control.snapshot(self.lease)["state"]["sit_phase"], "unverified")
        self.assertFalse(self.control.snapshot(self.lease)["check_sit"])
        self.sport.Sit.assert_not_called()

    @patch("as2_live.monotonic")
    def test_seated_hold_rejects_conflicting_query_or_stale_imu(self, clock):
        for i in range(44):
            clock.return_value = 10 + .05 * i
            self.seat_frame(i)
        code, result = self.http("/live/enable", {"seat_only": True})
        self.assertEqual(code, 200)
        self.lease = result["lease"]
        key = self.control.snapshot(self.lease)["escape"]
        for name, flag in (("NORMAL_WALK", "1"), ("SIT", "2"), (None, "1")):
            self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name=name, process_state=flag))
            self.assertEqual(self.http("/live/escape", key)[0], 409)
        clock.return_value += .3
        self.sport.GetState.return_value = (0, dict(fsm_id="23", fsm_name="SIT", process_state="1"))
        self.assertEqual(self.http("/live/escape", key)[0], 409)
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
        self.assertEqual(self.http("/live/enable", {"seat_only":True})[0], 409)
        self.control.pose_since -= 3
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        code, data = self.http("/live/enable", {"seat_only":True})
        self.assertEqual(code, 200)
        self.lease = data["lease"]
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["seat_only"])
        self.assertEqual(status["allowed"], ["stop"])
        key = status["escape"]
        self.assertEqual(key["kind"], "exit")
        self.assertEqual(self.http("/live/api/command/stand-up", {})[0], 403)
        self.assertEqual(self.shortcut("GetVolume")[0], 403)
        for result, reason in [((3104, None), "查询超时"), ((3203, None), "SDK 错误 3203"),
                               ((0, {"fsm_id":23,"process_state":1}), "忙碌"),
                               ((0, {"fsm_id":3,"process_state":0}), "已不是坐姿"),
                               ((0, {}), "缺少")]:
            self.sport.GetState.return_value = result
            code, response = self.http("/live/escape", key)
            self.assertEqual(code, 409)
            self.assertIn(reason, response["error"])
            self.assertTrue(self.control.snapshot(self.lease)["seat_only"])
            self.sport.Sit.assert_not_called()
        self.sport.GetState.return_value = (0, {"fsm_id":"23","process_state":"0"})
        self.sport.Sit.return_value = 0
        self.assertEqual(self.http("/live/escape", key)[0], 200)
        self.assertFalse(self.control.snapshot(self.lease)["armed"])
        self.sport.Sit.assert_called_once_with(False)
        self.stop.StopMove.assert_not_called()

    def test_esc_rechecks_pose_after_get_state_and_respects_failed_stops(self):
        self.enable()
        self.frame(23, progress=1)
        self.control.pose_since -= 3
        key = self.control.snapshot(self.lease)["escape"]
        self.sport.GetState.side_effect = lambda: self.frame(3) or (0, {"fsm_id":23,"process_state":0})
        self.assertEqual(self.http("/live/escape", key)[0], 409)
        self.frame(23)
        key = self.control.snapshot(self.lease)["escape"]
        self.stop.StopMove.return_value = -1
        self.assertEqual(self.http("/live/api/command/stop", {})[0], 502)
        status = self.control.snapshot(self.lease)
        self.assertTrue(status["armed"])
        self.assertEqual(self.http("/live/escape", key, **{"X-AS2-Input-Epoch":str(status["input_epoch"])})[0], 409)
        self.sport.Sit.assert_not_called()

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

    def test_delayed_move_loop_only_dispatches_latest_direction_and_drops_released_input(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        path = "/live/api/jog/forward"
        token = "delayed-loop"
        self.assertEqual(self.http(path, dict(phase="start", token=token))[0], 200)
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
        self.assertEqual(self.http("/live/steer", dict(token=token,revision=4,direction="right"))[0], 200)
        self.assertEqual(self.http(path, dict(phase="stop",token=token))[0], 200)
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
            self.assertEqual(self.http(path, dict(phase="start", token=token))[0], 200)
            time.sleep(.11)
            self.assertEqual(self.http("/live/steer", dict(token=token, revision=1, direction="right"))[0], 200)
            self.assertFalse(sent.is_set())
        finally:
            resume.set()
        self.assertTrue(sent.wait(.3))
        self.assertEqual(self.http(path, dict(phase="stop", token=token))[0], 200)
        self.assertTrue(transport.on_loop)
        for topic, packet in transport.sent:
            self.assertEqual(topic, "rt/api/sport/request")
            self.assertEqual(packet["header"]["identity"]["api_id"], 1008)
            self.assertEqual(json.loads(packet["parameter"]), {"x": 0, "y": -.08, "z": 0})
        self.assertGreaterEqual(control.snapshot()["timing"]["move_merged"], 1)

    def test_stale_sport_feedback_cancels_callback_already_in_sdk_loop(self):
        self.enable()
        loop = self.control._move_loop = Mock()
        self.assertEqual(self.http("/live/api/jog/forward", dict(phase="start", token="delayed-start"))[0], 200)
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
        self.assertEqual(self.http("/live/api/jog/forward", {"phase":"start", "token":token})[0], 200)
        data = dict(token=token, direction="right", revision=1)
        self.assertEqual(self.http("/live/steer", data)[0], 200)
        self.assertTrue(turned.wait(.3))
        self.assertEqual(self.http("/live/steer", dict(data, direction="back"))[0], 409)
        self.assertEqual(self.http("/live/api/jog/forward", {"phase":"renew", "token":token})[0], 409)
        self.assertEqual(self.http("/live/api/jog/right", {"phase":"renew", "token":token})[0], 200)
        self.stop.StopMove.assert_not_called()
        self.assertEqual(self.http("/live/api/jog/right", {"phase":"stop", "token":token})[0], 200)
        self.assertEqual(self.http("/live/steer", dict(data, revision=2))[0], 409)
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
        self.assertEqual(self.http(path, dict(token=token, phase="start", profile="normal"))[0], 200)
        self.sport.Move.assert_called_with(.30, 0, 0)
        self.assertEqual(self.http(path, dict(token=token, phase="renew", profile="brisk"))[0], 400)
        self.assertEqual(self.http(path, dict(token=token, phase="renew"))[0], 200)
        self.assertEqual(self.http("/live/steer", dict(token=token, revision=1, direction="forward+turn-left"))[0], 200)
        self.assertTrue(combined.wait(.3))
        self.assertIn(self.http(path, dict(token=token, phase="stop"))[0], (200, 202))
        self.sport.SpeedLevel.assert_not_called()
        self.stop.StopMove.assert_called_once()

    def test_speed_allowlist_and_diagonal_limits(self):
        from as2_control import DRIVE_SPEEDS
        self.enable()
        path = "/live/api/jog/back+right+turn-right"
        for bad in (1, None, {}, [1, 2, 3], "turbo"):
            self.assertEqual(self.http(path, dict(token="speed-brisk", phase="tap", profile=bad))[0], 400)
        self.sport.Move.assert_not_called()
        for name, (x, y, z) in DRIVE_SPEEDS.items():
            for vx, vy, yaw in self.control.jog_profiles[name].values():
                self.assertLessEqual((vx / x)**2 + (vy / y)**2, 1.000001)
                self.assertLessEqual(abs(yaw), z)
        self.assertEqual(self.http(path, dict(token="speed-brisk", phase="tap", profile="brisk"))[0], 200)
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
        self.assertEqual(self.http(path, dict(phase="start", token=token))[0], 200)
        data = dict(token=token, direction="forward+turn-left", revision=1)
        self.assertEqual(self.http("/live/steer", data)[0], 200)
        self.assertTrue(combined.wait(.3))
        self.assertEqual(self.http(path + "+turn-left", dict(phase="renew", token=token))[0], 200)
        self.frame()
        self.assertEqual(self.http("/live/steer", dict(data, direction="forward", revision=2))[0], 200)
        self.assertTrue(straight.wait(.3))
        self.assertEqual(self.http("/live/steer", data)[0], 409)
        self.stop.StopMove.assert_not_called()
        self.assertIn(self.http(path, dict(phase="stop", token=token))[0], (200, 202))
        self.assertEqual(self.http("/live/steer", dict(data, revision=3))[0], 409)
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
            self.assertEqual(self.http(path + bad, dict(phase="start", token=token))[0], 404)
        self.sport.Move.assert_not_called()
        self.assertEqual(self.http(path + "back+right+turn-right", dict(phase="start", token=token))[0], 200)
        vx, vy, yaw = self.sport.Move.call_args.args
        self.assertAlmostEqual(vx, -.12 / 2**.5)
        self.assertAlmostEqual(vy, -.08 / 2**.5)
        self.assertEqual(yaw, -.25)
        for bad in ("forward+back", "left+left", "turn-left+turn-right"):
            self.assertEqual(self.http("/live/steer", dict(token=token, direction=bad, revision=1))[0], 409)
        self.assertIn(self.http(path + "stop", dict(phase="stop", token=token))[0], (200, 202))

    def test_steer_rejects_foreign_expired_or_stale_input(self):
        self.enable()
        data = dict(token="validated-hold", direction="right", revision=1)
        self.assertEqual(self.http("/live/steer", {})[0], 400)
        self.assertEqual(self.http("/live/steer", data)[0], 403)
        self.assertEqual(self.http("/live/api/jog/forward", {"phase":"start","token":data["token"]})[0], 200)
        self.assertEqual(self.http("/live/steer", data, **{"X-AS2-Lease":"other"})[0], 403)
        self.assertEqual(self.http("/live/steer", data, **{"X-AS2-Input-Epoch":"9"})[0], 403)
        self.assertEqual(self.http("/live/steer", data, **{"X-AS2-Time":"0"})[0], 409)
        self.assertEqual(self.http("/live/steer", dict(data, token="other-key"))[0], 409)
        self.assertEqual(self.http("/live/steer", dict(data, direction="stand-up"))[0], 409)
        self.assertEqual(self.http("/live/steer", dict(data, revision=True))[0], 400)
        with self.control._motion:
            self.control._current.expires = time.monotonic() - 1
        self.assertEqual(self.http("/live/steer", data)[0], 409)
        self.assertTrue(all(c.args == (.12,0,0) for c in self.sport.Move.call_args_list))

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
        while not self.stop.StopMove.called and time.monotonic() < deadline:
            time.sleep(.02)
        self.stop.StopMove.assert_called_once()
        self.assertEqual(self.http(path, {"phase": "renew", "token": token})[0], 403)
        paused = self.http("/live/status", {})[1]
        self.assertTrue(paused["paused"])
        self.assertFalse(paused["armed"])
        self.assertNotIn("forward", paused["allowed"])
        self.assertEqual(self.http("/live/api/command/speed-low", {})[0], 403)
        self.assertEqual(self.http("/live/enable", {})[0], 409)
        self.frame()
        recovered = self.http("/live/status", {})[1]
        self.assertTrue(recovered["armed"])
        self.assertFalse(recovered["paused"])
        self.assertEqual(recovered["input_epoch"], 1)
        self.assertEqual(self.http(path, {"phase":"start","token":"delayed123"})[0],403)
        self.assertEqual(self.http("/live/api/command/speed-low", {})[0],403)
        self.sport.SpeedLevel.assert_not_called()
        self.sport.Move.assert_called_once()
        headers = {"X-AS2-Input-Epoch":"1"}
        self.assertEqual(self.http(path, {"phase":"renew","token":token}, **headers)[0],409)
        self.assertEqual(self.http(path, {"phase":"start","token":"newpress123"}, **headers)[0],200)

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
        self.assertEqual(self.http(path, {"phase":"start","token":"held-key1"})[0],200)
        with self.control.guard:
            self.control.received -= MAX_AGE + .05
        self.frame()
        deadline = time.monotonic() + 1
        while not self.stop.StopMove.called and time.monotonic() < deadline:
            time.sleep(.01)
        self.stop.StopMove.assert_called_once()
        self.sport.Move.assert_called_once()
        self.assertTrue(self.http("/live/status", {})[1]["armed"])
        self.assertEqual(self.http(path, {"phase":"renew","token":"held-key1"})[0],403)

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
        self.assertEqual(self.http("/live/api/command/speed-low", {})[0], 403)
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
        self.assertEqual(self.http("/live/enable", {}, **{"X-AS2-Lease":"other"})[0], 409)
        clock.return_value += 60
        self.frame()
        self.assertEqual(self.http("/live/api/command/speed-low", {}, **{"X-AS2-Input-Epoch":"1"})[0], 403)
        resumed = self.http("/live/status", {})[1]
        self.assertTrue(resumed["armed"])
        self.assertEqual(resumed["input_epoch"], 1)
        self.assertEqual(resumed["input_reason"], "heartbeat")
        self.assertEqual(self.http("/live/api/command/speed-low", {})[0], 403)
        self.assertFalse(self.sport.mock_calls)

    def test_pause_retires_motion_reserves_owner_and_ignores_duplicate_pause(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.assertEqual(self.http(path, {"phase":"start","token":"old-hold"})[0], 200)
        self.http("/live/pause", {}, **{"X-AS2-Lease":"other"})
        self.assertEqual(self.control.input_epoch, 0)
        self.http("/live/pause", {})
        self.assertIsNone(self.control._current)
        passive = self.http("/live/status", {}, **{"X-AS2-Background":"1"})[1]
        self.assertTrue(passive["paused"])
        self.assertEqual(passive["allowed"], ["stop"])
        self.assertEqual(self.control.until, 0)
        self.assertEqual(self.http(path, {"phase":"start","token":"late-key"})[0], 403)
        deadline = time.monotonic() + 1
        while self.control._stop_required and time.monotonic() < deadline:
            time.sleep(.01)
        self.stop.StopMove.assert_called_once()
        self.frame()
        status = self.http("/live/status", {}, **{"X-AS2-Reset-Input":"1"})[1]
        self.assertTrue(status["armed"])
        self.assertEqual(status["input_epoch"], 1)
        self.assertEqual(self.http(path, {"phase":"renew","token":"old-hold"})[0], 403)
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
        self.assertEqual(self.http(path, {"phase": "start", "token": token})[0], 200)

        def delayed_reply():
            pending = self.control.snapshot(self.lease)
            self.assertEqual(pending["warning"], "正在停止移动")
            self.assertEqual(pending["allowed"], ["stop"])
            self.assertIsNone(self.control._current)
            # Model an 800 ms reply using the actual timeout given to the SDK.
            return 0 if self.stop.SetTimeout.call_args.args[0] >= .8 else 3104

        self.stop.StopMove.side_effect = delayed_reply
        code, result = self.http(path, {"phase": "stop", "token": token})
        self.assertEqual(code, 200)
        self.assertTrue(result["acknowledged"])
        self.stop.SetTimeout.assert_called_with(1.0)
        self.stop.StopMove.assert_called_once()
        self.assertFalse(self.control.snapshot(self.lease)["warning"])

    def test_slow_stop_runs_once_in_background_without_replaying_keys(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.assertEqual(self.http(path, {"phase": "start", "token": "first-key"})[0], 200)
        entered, release = Event(), Event()
        def delayed():
            entered.set()
            return 0 if release.wait(2) else 3104

        self.stop.StopMove.side_effect = delayed
        try:
            code, data = self.http(path, {"phase": "stop", "token": "first-key"})
            self.assertEqual(code, 202)
            self.assertFalse(data["acknowledged"])
            self.assertTrue(data["stop_pending"])
            self.assertTrue(entered.wait(1))
            job = self.control._stop_job
            self.assertEqual(self.http("/live/api/command/stop", {})[0], 202)
            self.frame()
            pending = self.http("/live/status", {})[1]
            self.assertTrue(pending["armed"] and pending["stop_pending"])
            self.assertEqual(pending["allowed"], ["stop"])
            fresh = {"X-AS2-Input-Epoch":str(pending["input_epoch"])}
            self.assertEqual(self.http(path, {"phase":"start", "token":"second-key"}, **fresh)[0], 409)
            self.assertEqual(self.http("/live/api/command/sit", {}, **fresh)[0], 409)
            self.sport.Sit.assert_not_called()
            self.stop.StopMove.assert_called_once()
        finally:
            release.set()
        job.result(timeout=1)
        self.assertFalse(self.control.snapshot(self.lease)["stop_pending"])
        self.assertEqual(self.http(path, {"phase":"renew", "token":"first-key"}, **fresh)[0], 409)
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
            code, reply = self.http("/live/api/command/stop", {})
            self.assertEqual(code, 200)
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
        code, result = self.http("/live/api/command/stop", {})
        self.assertEqual(code, 502)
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
            self.assertEqual(self.http("/live/api/command/stop", {})[0], 502)
            self.assertTrue(self.http("/live/status", {})[1]["stop_failed"])
            self.assertTrue(done.wait(1))
        self.assertEqual(self.stop.StopMove.call_count, 2)
        self.sport.Move.assert_not_called()

    def test_lock_retires_jog_and_stop_is_always_available(self):
        self.enable()
        path = "/live/api/jog/forward"
        self.assertEqual(self.http(path, {"phase": "start", "token": "running123"})[0], 200)
        self.http("/live/disable", {})
        self.lease = ""
        self.assertEqual(self.http("/live/api/command/stop", {})[0], 200)
        self.assertTrue(self.stop.StopMove.called)
        self.assertEqual(self.http(path, {"phase": "start", "token": "running123"})[0], 403)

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
