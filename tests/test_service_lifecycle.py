"""Local service cleanup should also work on exceptional exits."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import httpx
from tests.as2_fixture import running

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer
from worker_io import stop_worker


class ServiceLifecycleTests(unittest.TestCase):
    def test_partial_startup_unwinds_in_reverse_order(self):
        calls = []

        class Failing(LocalServer):
            def configure(self):
                self.cleanup.callback(calls.append, "first")
                self.cleanup.callback(calls.append, "second")
                raise RuntimeError("startup")

        with self.assertRaisesRegex(RuntimeError, "startup"):
            Failing(0, [])
        self.assertEqual(calls, ["second", "first"])

    def test_failed_cleanup_still_closes_socket_and_other_resources_once(self):
        close = Mock()
        with self.assertRaisesRegex(RuntimeError, "cleanup"), LocalServer(0, []) as server:
            server.cleanup.callback(close)
            server.cleanup.callback(Mock(side_effect=RuntimeError("cleanup")))
        self.assertEqual(server.socket.fileno(), -1)
        server.cleanup.close()
        close.assert_called_once_with()

    def test_loopback_rebind_and_reject_ambiguous_headers(self):
        from dashboard import make_server

        port = 0
        for _ in range(2):
            with running(make_server(port)) as server:
                port = server.server_port
                origin = f"http://127.0.0.1:{port}"
                with httpx.Client(base_url=origin, trust_env=False) as client:
                    self.assertTrue(client.get("/health/ready").json()["ready"])
                    for key in ("X-AS2-Time", "X-AS2-Lease", "Content-Type"):
                        headers = [("Origin", origin), (key, "1"), (key, "2")]
                        self.assertEqual(client.post("/live/status", headers=headers).status_code, 400)
                    for path in ("/.env", "/.git/config", "/web/dashboard.py", "/sensors/../server.py"):
                        self.assertEqual(client.get(path).status_code, 404)
                    self.assertEqual(client.get("/health/live", headers={"host": "example.org"}).status_code, 403)

    def test_optional_worker_failure_leaves_dashboard_usable(self):
        from tests.as2_fixture import isolated_dashboard
        with patch("sensor_worker.launch", side_effect=OSError("private detail")):
            with running(isolated_dashboard()) as server:
                with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False) as client:
                    self.assertEqual(client.get("/health/ready").status_code, 200)
                    result = client.get("/health/services")
                    self.assertTrue(result.json()["degraded"])
                    self.assertNotIn("private detail", result.text)
                    self.assertEqual(client.get("/sensors/state").status_code, 503)
                    self.assertEqual(client.get("/api/simulation").status_code, 200)

    def test_unresponsive_worker_is_reaped(self):
        process = Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired("worker", 2),
                                    subprocess.TimeoutExpired("worker", 4), 0]
        stop_worker(process)
        process.stdin.close.assert_called_once_with()
        process.terminate.assert_called_once_with()
        process.kill.assert_called_once_with()
        self.assertEqual(process.wait.call_count, 3)
        process.stdout.close.assert_called_once_with()
