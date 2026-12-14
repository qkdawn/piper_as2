"""End-to-end loopback tests with fake WebRTC transport, no robot connection."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
from threading import Thread
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from dashboard import make_server
    from as2_live import LiveControl
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_connect", "unitree_webrtc_sdk"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


class DashboardCase(unittest.TestCase):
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

    def expect(self, status, path, data, **headers):
        code, body = self.http(path, data, **headers)
        self.assertEqual(code, status, (path, body))
        return body

    def enable(self):
        self.frame()
        data = self.expect(200, "/live/enable", {})
        self.lease = data["lease"]
