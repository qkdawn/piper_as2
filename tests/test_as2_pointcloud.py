from pathlib import Path
import runpy
import struct
from threading import Event, Thread
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np


pointcloud = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "script" / "as2-pointcloud.py")
)
cloud_xyz = pointcloud["cloud_xyz"]
CloudServer = pointcloud["CloudServer"]
Frame = pointcloud["Frame"]

from as2_camera import CAMERA_FRAME, Camera, CameraUnavailable
from server import make_control_server
from tests.as2_fixture import LoopbackCase


JPEG = b"\xff\xd8test JPEG\xff\xd9"


def sample():
    point = lambda x, y, z: struct.pack(">fffI", z, x, y, 0)
    return SimpleNamespace(
        fields=[
            SimpleNamespace(name=axis, offset=offset, datatype=7, count=1)
            for axis, offset in [("z", 0), ("x", 4), ("y", 8)]
        ],
        width=2, height=2, point_step=16, row_step=36, is_bigendian=True,
        data=(point(1, 2, 3) + point(4, 5, 6) + b"pad!"
              + point(7, 8, 9) + point(float("nan"), 10, 11) + b"pad!"),
    )


class CloudTests(LoopbackCase):
    def test_preserves_xyz_across_padded_big_endian_rows(self):
        xyz = cloud_xyz(sample(), max_points=4)
        np.testing.assert_array_equal(xyz, [[1, 2, 3], [4, 5, 6], [7, 8, 9]])
        np.testing.assert_array_equal(cloud_xyz(sample(), max_points=2), [[1, 2, 3], [7, 8, 9]])

    def test_rejects_truncated_frames(self):
        message = sample()
        message.data = message.data[:-1]
        with self.assertRaises(ValueError):
            cloud_xyz(message, max_points=4)

    def test_busy_camera_reuses_only_a_recent_frame(self):
        client = Mock()
        client.GetImageSample.return_value = 0, JPEG
        factory = Mock(return_value=client)
        camera = Camera("test", client_factory=factory)
        capturing = Event()
        release = Event()

        def slow_frame():
            capturing.set()
            if not release.wait(3):
                raise TimeoutError
            return 0, JPEG

        factory.assert_not_called()
        with patch("as2_camera.monotonic", return_value=10) as clock:
            self.assertEqual(camera.frame(), JPEG)
            client.GetImageSample.side_effect = slow_frame
            thread = Thread(target=camera.frame)
            thread.start()
            try:
                self.assertTrue(capturing.wait(3))
                self.assertEqual(camera.frame(), JPEG)
                clock.return_value = 11
                with self.assertRaises(CameraUnavailable):
                    camera.frame()
                self.assertEqual(client.GetImageSample.call_count, 2)
            finally:
                release.set()
                thread.join()
        factory.assert_called_once_with("test")

    def test_dashboard_pages(self):
        self.serve(CloudServer(0, "test"))
        home = self.request("/").decode()
        tabs = ["机械狗测试", "机械狗点云测试", "机械狗相机测试"]
        positions = [home.index(label) for label in tabs]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('href="/" aria-current="page"', home)
        self.assertIn('href="/camera"', home)
        self.assertNotIn("/assets/as2-camera.js", home)
        self.assertIn(b'id="device-controls"', self.request("/before/arm-test/python"))
        for path, marker in (("/pointcloud", 'src="/pointcloud/viewer"'), ("/camera", 'id="camera-frame"')):
            with self.subTest(path=path):
                page = self.request(path).decode()
                self.assertIn(f'href="{path}" aria-current="page"', page)
                self.assertIn(marker, page)
                self.assertNotIn("/assets/as2.js", page)
        self.assertIn(b'/assets/as2-camera.js', self.request("/camera"))
        self.assertIn(b'<canvas id="cloud"', self.request("/pointcloud/viewer"))
        self.request("/assets/as2-camera.js")
        self.request("/viewer.js")

    def test_cloud_cache(self):
        dashboard = self.serve(CloudServer(0, "test"))
        _, headers = self.request("/cloud", expected=204, with_headers=True)
        self.assertEqual(headers["X-Cloud-State"], "waiting")
        payload = struct.pack("<3f", 1, 2, 3)
        dashboard.latest = Frame(1, monotonic(), "test", payload)
        points, headers = self.request("/cloud", with_headers=True)
        self.assertEqual((points, headers["X-Cloud-State"]), (payload, "live"))
        self.assertEqual(self.request("/cloud", expected=304, **{"If-None-Match": headers["ETag"]}), b"")

    def test_read_only_camera_and_error_recovery(self):
        camera = self.serve(make_control_server(0, camera_only=True))
        client = Mock()
        client.GetImageSample.side_effect = [(0, list(JPEG)), (0, b"truncated"), (3102, None), (0, JPEG)]
        camera.camera = Camera("test", client_factory=lambda _: client)
        self.serve(CloudServer(0, "test")).camera_port = camera.server_port
        self.request("/api/status", server=camera, expected=404)
        self.request("/api/command/stand-up", b"", server=camera, Origin=None, expected=403)
        self.request("/api/command/stand-up", b"", server=camera, expected=404)
        self.request(CAMERA_FRAME, b"", expected=404)
        for server in (camera, self.app):
            self.request(CAMERA_FRAME, server=server, Host="bad.test", expected=403)
        client.GetImageSample.assert_not_called()
        image, headers = self.request(CAMERA_FRAME, with_headers=True)
        self.assertEqual(image, JPEG)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        for failure in ("truncated", "SDK error"):
            with self.subTest(failure=failure):
                error = self.request(CAMERA_FRAME, expected=503)
                self.assertIsInstance(error, dict)
                self.assertIn("error", error)
        self.assertEqual(self.request(CAMERA_FRAME), JPEG)

    def test_control_forwarding(self):
        upstream = self.serve(make_control_server(0))
        control = upstream.control = Mock(actions={"stand-up"}, jogs={"forward"})
        control.status.return_value = (200, {"state": {"fsm_id": 1}})
        control.command.return_value = (409, {"error": "simulated rejection"})
        control.jog.return_value = (200, {"accepted": True})
        self.serve(CloudServer(0, "test")).control_port = upstream.server_port
        self.assert_control_boundary()
        control.command.assert_not_called()
        result = self.request("/api/command/stand-up", b"", expected=409)
        self.assertEqual(result, {"error": "simulated rejection"})
        control.command.assert_called_once_with("stand-up")
        self.request("/api/jog/forward", {"phase": "tap", "token": "test-move"})
        control.jog.assert_called_once_with("forward", "tap", "test-move", "fine")
