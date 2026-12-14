from pathlib import Path
from unittest.mock import patch

from dashboard_case import DashboardCase
from as2_live import LOWSTATE_MAX_AGE, MAX_AGE


class DashboardTest(DashboardCase):
    def test_experiment_modes_share_navigation_without_starting_engines(self):
        for path in ("/simulation", "/lab", "/simulation?mode=mujoco"):
            with self.subTest(path=path):
                status, body = self.http(path)
                self.assertEqual(status, 200)
                self.assertIn(b"/simulation?mode=mujoco", body)
                self.assertIn(b"/pointcloud", body)
                self.assertNotIn(b"/drive-sticks.js", body)
                self.assertNotIn(b"/assets/as2-camera.js", body)
        self.assertIsNone(self.app.navigation.worker)
        self.assertIsNone(self.app.simulation.process)

    def test_real_and_simulated_controls_are_isolated(self):
        for path in ("/live.js", "/dashboard.css", "/assets/as2-camera.js", "/pointcloud/viewer",
                     "/assets/input.js", "/nav/input.js", "/assets/as2.js", "/viewer.js", "/cloud", "/drive.css", "/drive.js",
                     "/drive-twin.js", "/drive-sticks.js", "/workspace.css", "/workspace.js"):
            self.assertEqual(self.http(path)[0], 200, path)
        real = self.http("/real")[1]
        self.assertNotIn(b"/preview/", real)
        self.assertIn(b"/assets/as2-camera.js", real)
        self.assertEqual(self.http("/camera")[0], 302)
        self.enable()
        self.assertEqual(self.http("/api/command/stand-up", {})[0], 200)
        self.assertEqual(self.http("/api/status")[1]["state"]["fsm_id"], 2)
        self.assertEqual(self.http("/live/status", {})[1]["state"]["fsm_id"], 3)
        self.assertFalse(self.sport.mock_calls)

    def test_overview_and_navigation_are_read_only(self):
        from as2_platform import sensor_page
        home = self.http("/")[1]
        self.assertNotIn(b"/assets/as2.js", home)
        self.assertNotIn(b"/live.js", home)
        with patch("dashboard.body_snapshots", side_effect=AssertionError("unexpected diagnostic read")):
            self.assertEqual(set(self.http('/api/overview')[1]), {'recordings', 'sensors'})
            self.assertIsNone(self.http('/api/overview/live')[1]['mode'])
        for page in (home, sensor_page(False), sensor_page(True), self.http("/real")[1],
                     self.http("/simulation")[1], self.http("/pointcloud")[1]):
            self.assertEqual(page.count(b'aria-current="page"'), 1)
            self.assertIn(b'?replay=latest#library', page)
            self.assertIn(b'?replay=latest#map', page)
        self.assertFalse(self.sport.mock_calls)

    def test_capture_and_replay_do_not_share_map_controls(self):
        from as2_platform import sensor_page
        capture, replay = sensor_page(False), sensor_page(True)
        for page in (capture, replay):
            self.assertIn(b"http://127.0.0.1:8765/real", page)
            self.assertIn(b"http://127.0.0.1:8765/simulation", page)
        for source in ("wifi", "wired", "rtc", "bridge"):
            self.assertIn(f'value="{source}"'.encode(), capture)
        for component in (b'libraryTemplate', b'playbackTemplate', b'walkPanel'):
            self.assertIn(component, replay)
            self.assertNotIn(component, capture)
        self.assertNotIn(b'walkPanel', self.http("/simulation")[1])
        self.assertEqual(self.http("/walk")[0], 302)
        self.assertFalse(self.http('/api/state')[1]['active'])
        self.assertFalse(self.sport.mock_calls)

    def test_archive_only_records_explicit_batches_locally(self):
        from tempfile import TemporaryDirectory
        from uuid import uuid4
        import resource_store as store

        key = 'sim-' + uuid4().hex
        with TemporaryDirectory() as tmp, patch.object(store, 'HOME', Path(tmp) / 'store'):
            self.assertEqual(self.http('/archive.js')[0], 200)
            body = dict(id=key, mode='mujoco', start=True, full=True, frames=[
                dict(elapsed=0, truth=[1, 0, 0], scan=[1.5] * 360)
            ])
            self.assertEqual(self.http('/api/archive', body, Origin='http://other')[0], 403)
            self.assertFalse(store.HOME.exists())
            status, result = self.http('/api/archive', body)
            self.assertEqual(status, 200)
            self.assertFalse(result['finished'])
            self.assertEqual(store.read_frames(key, 0)['frames'], body['frames'])
            self.assertTrue(self.http('/api/archive', dict(id=key, mode='mujoco', finish=True))[1]['finished'])
            self.sport.Move.assert_not_called()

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

    def test_navigation_routes_are_isolated(self):
        for route in ("/kinematic-test", "/kinematic.js", "/api/lab", "/api/lab/nav2", "/api/lab/episode"):
            self.assertEqual(self.http(route)[0], 404)
        self.assertEqual(self.http("/api/lab", {"op":"join"})[0], 404)
        self.assertEqual(self.http("/api/control", {"op":"launch"}, Origin="http://other")[0], 403)
        self.assertEqual(self.http("/api/state")[1]["active"], False)
        self.assertFalse(self.sport.mock_calls)
