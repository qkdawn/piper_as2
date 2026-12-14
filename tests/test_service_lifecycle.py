"""Local service cleanup should also work on exceptional exits."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer, LoopbackHandler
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
            Failing(0, LoopbackHandler)
        self.assertEqual(calls, ["second", "first"])

    def test_failed_cleanup_still_closes_socket_and_other_resources_once(self):
        server = LocalServer(0, LoopbackHandler)
        close = Mock()
        server.cleanup.callback(close)
        server.cleanup.callback(Mock(side_effect=RuntimeError("cleanup")))
        with self.assertRaisesRegex(RuntimeError, "cleanup"):
            server.server_close()
        self.assertEqual(server.socket.fileno(), -1)
        server.server_close()
        close.assert_called_once_with()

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
