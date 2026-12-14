import importlib.util
from pathlib import Path
import sys
import unittest

if not all(importlib.util.find_spec(k) for k in ("scipy", "rosbags", "cyclonedds")):
    raise unittest.SkipTest("Requires DDS environment")

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"script/experiments"))
from relocalize_walk import solve, cKDTree, level_scan, hypotheses


class ColdStartTest(unittest.TestCase):
    def test_unknown_position_and_heading(self):
        rng = np.random.default_rng(42)
        floor = rng.uniform([-2, -2, 0], [2, 2, 0], (500, 3))
        structures = rng.uniform([-2, -2, .15], [2, 2, 2.9], (1200, 3))
        model = np.vstack((floor, structures))
        yaw = np.radians(-57)
        c, s = np.cos(yaw), np.sin(yaw)
        rotation = np.array([[c, 0, s], [s, 0, -c], [0, 1, 0]])
        scan = (model-[.6, -.4, .4]) @ rotation
        result = solve(model, cKDTree(model), scan, np.array([0., 9.81, 0.]))
        np.testing.assert_allclose(result["xy"], [.6, -.4], atol=.005)
        self.assertAlmostEqual(result["yaw"], yaw, places=3)

    def test_reject_floor_only_and_ambiguous_geometry(self):
        with self.assertRaises(ValueError):
            level_scan(np.zeros((10, 3)), np.array([0., 9.8, 0.]))
        line = np.column_stack((np.linspace(-1, 1, 100), np.zeros(100), np.ones(100)))
        with self.assertRaises(ValueError):
            hypotheses(line, line)
