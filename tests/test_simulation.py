"""No robot connection. Run from the WebRTC test environment."""
import json
import sys
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from simulation.manager import PYTHON, Simulation


class TestWorker(unittest.TestCase):
    def test_unavailable(self):
        sim = Simulation(Path("missing/python.exe"))
        self.assertEqual(sim.request("start")[0], 503)
        self.assertFalse(sim.request("state")[1]["valid"])
        sim.close()
        self.assertEqual(sim.request("start")[0], 503)

    @unittest.skipUnless(PYTHON.exists(), "Prepare .venv-sim first")
    def test_server(self):
        from dashboard import make_server
        server = make_server(0, offline=True)
        self.addCleanup(server.control.close)
        self.addCleanup(server.session.close)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        port = server.server_port
        connection = HTTPConnection("127.0.0.1", port)
        connection.request("POST", "/live/enable", headers={"Origin": f"http://127.0.0.1:{port}"})
        self.assertEqual(connection.getresponse().status, 403)
        connection.close()

        def call(op="state", instance=None, expect=200, origin=None):
            connection = HTTPConnection("127.0.0.1", port, timeout=25)
            headers = {"Origin": origin or f"http://127.0.0.1:{port}"}
            body = None if op == "state" else json.dumps({"op": op, "instance": instance})
            connection.request("GET" if body is None else "POST", "/api/simulation", body, headers)
            response = connection.getresponse()
            payload = json.loads(response.read())
            connection.close()
            self.assertEqual(response.status, expect, payload)
            return payload

        self.assertFalse(call()["valid"])
        call("start", expect=403, origin="https://example.org")
        call("invalid", expect=400)
        self.assertIsNone(server.simulation.process)
        initial = call("start")
        proc = server.simulation.process
        key = initial["instance"]
        self.assertEqual(initial, call())
        self.assertEqual(call("step", key)["time"], initial["step"])
        call("resume", key)
        time.sleep(.09)
        call("step", key, 409)
        paused = call("pause", key)
        self.assertGreater(paused["frame"], 1)
        time.sleep(.03)
        self.assertEqual(paused, call())
        new = call("reset", key)
        self.assertNotEqual(key, new["instance"])
        self.assertEqual(dict(initial, instance=new["instance"]), new)
        call("resume", key, 409)
        self.assertFalse(call("stop", new["instance"])["valid"])
        self.assertIsNotNone(proc.poll())
        call("start")
        second = server.simulation.process
        second.kill()
        second.wait(timeout=3)
        self.assertFalse(call(expect=503)["valid"])
        self.assertIsNone(server.session.conn)
        call("start")
        third = server.simulation.process
        server.simulation.close()
        self.assertIsNotNone(third.poll())
