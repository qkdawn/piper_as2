"""Local MJCF checks. No device or ROS services."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"script/experiments"))
from gait_response import DURATION, TWISTS, ground, half_response, load_model, references, rubble, simulate


class GaitResponse(unittest.TestCase):
    def test_signed_response_and_unavailable(self):
        values = np.array([[-.2, -.3, 0.]]*10)
        self.assertEqual(half_response(values, [-.3, .3, 0], .01), [.09, None, None])
        self.assertEqual(half_response(values[:2], [-.3, .3, 0], .01), [None]*3)

    def test_ground_fingerprint(self):
        self.assertEqual(ground("rough", 42)[1], ground("rough", 42)[1])
        self.assertNotEqual(ground("rough", 42)[1], ground("rough", 43)[1])

    def test_mobile_stone_contact(self):
        stones = rubble(42)
        model = load_model(stones=stones)
        commands = references("trot", model.opt.timestep)["combined"]
        result = simulate(model, None, np.asarray(commands), TWISTS["combined"])
        self.assertGreater(result["stoneContactS"], 0.)
        self.assertGreater(max(result["finalStoneShiftM"]), .01)
        self.assertEqual(len(result["finalStoneShiftM"]), len(stones))
        if result["status"] == "nonfoot_contact":
            self.assertLess(result["impact"]["time"], result["duration"])

    def test_lateral_on_free_base(self):
        model = load_model()
        commands = references("trot", model.opt.timestep)
        for name in ("left", "right"):
            result = simulate(model, None, np.asarray(commands[name]), TWISTS[name])
            self.assertEqual(result["status"], "elapsed")
            self.assertEqual(result["duration"], DURATION)
            self.assertAlmostEqual(sum(result["supportSeconds"]), DURATION)
            self.assertGreater(result["meanTwist"][1]*TWISTS[name][1], 0)
            self.assertIsNotNone(result["halfResponseS"][1])
            self.assertGreater(max(result["footTangentM"].values()), 0.)
            self.assertEqual(len(result["footTangentM"]), 4)
            self.assertGreater(result["maxFootRadiusM"], .2)
