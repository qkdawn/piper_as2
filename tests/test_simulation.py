"""No robot connection. Run from the WebRTC test environment."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock
from tests.as2_fixture import LoopbackCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from simulation.manager import PYTHON, Simulation


class TestWorker(LoopbackCase):
    def test_unavailable(self):
        sim = Simulation(Path("missing/python.exe"))
        self.assertEqual(sim.health()["status"], "unavailable")
        self.assertEqual(sim.request("start")[0], 503)
        self.assertFalse(sim.request("state")[1]["valid"])
        sim.close()
        self.assertEqual(sim.request("start")[0], 503)

    def test_worker_loss_invalidates_instance(self):
        for failure in (BrokenPipeError(), None):
            with self.subTest(stage="write" if failure else "read"):
                sim = Simulation()
                sim.process, sim.instance = Mock(), "old"
                sim.process.stdin.write.side_effect = failure
                sim.replies = Mock()
                sim.replies.get.return_value = None
                code, state = sim.request("state")
                self.assertEqual((code, state["valid"], sim.process, sim.instance), (503, False, None, None))

    @unittest.skipUnless(PYTHON.exists(), "Prepare .venv-sim first")
    def test_server(self):
        from dashboard import make_server
        server = self.serve(make_server(0))
        self.request("/live/enable", b"", expected=409)

        def call(op="state", instance=None, expect=200, origin=None):
            body = None if op == "state" else {"op": op, "instance": instance}
            return self.request("/api/simulation", body, expected=expect, timeout=25, Origin=origin or self.origin)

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
        self.assertEqual(server.simulation.health()["status"], "failed")
        self.assertFalse(call(expect=503)["valid"])
        self.assertIsNone(server.session.conn)
        call("start")
        self.assertEqual(server.simulation.health()["status"], "running")
        third = server.simulation.process
        server.simulation.close()
        self.assertIsNotNone(third.poll())
