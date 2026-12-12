import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from simulation.assets import verify
from simulation.physics import Drop, JOINTS


class TestDrop(unittest.TestCase):
    def test_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "--fetch"):
                verify(Path(tmp))

    def test_drop(self):
        sim = Drop()
        initial = sim.observe()
        self.assertEqual(list(initial["joints_rad"]), list(JOINTS))
        for name, q in initial["joints_rad"].items():
            lo, hi = sim.model.joint(name).range
            self.assertTrue(lo <= q <= hi)
        sim.step()
        self.assertAlmostEqual(sim.observe()["time"], sim.dt)
        sim.step(4999)
        state = sim.observe()
        self.assertGreater(state["contacts"], 0)
        self.assertLess(state["position_m"][2], initial["position_m"][2])
        self.assertAlmostEqual(np.linalg.norm(state["quaternion_wxyz"]), 1)
        sim.reset()
        self.assertEqual(sim.observe(), initial)
