import sys
import unittest
from pathlib import Path
import importlib.util

if not all(importlib.util.find_spec(name) for name in ("rosbags", "cyclonedds", "scipy", "PIL")):
    raise unittest.SkipTest("Requires the DDS environment")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script/experiments"))
from refine_walk import floor_frame, fuse, transform
from walk_grid import votes, classify, FREE, UNKNOWN, OCCUPIED


class WalkTests(unittest.TestCase):
    def test_floor(self):
        x, y = np.indices((30, 30)).reshape(2, -1) * 0.05
        p = np.column_stack([x, y, -0.35 + 0.02 * x - 0.01 * y])
        frame = floor_frame(p)
        self.assertTrue(np.allclose(transform(p, frame)[:, 2], 0))
        self.assertAlmostEqual(np.linalg.det(frame[:3, :3]), 1.0)
        with self.assertRaises(ValueError):
            floor_frame(p[:3])

    def test_distinct_scan_votes(self):
        p = np.tile([1.01, 1.01, 0.4], (100, 1))
        self.assertEqual(len(fuse([p], 0.05)), 0)
        _, g, o, u = votes([p], 0.05, [[0, 0]])
        self.assertEqual(int(o.max()), 1)
        self.assertEqual(int((classify(g, o, u) == OCCUPIED).sum()), 0)
        _, g, o, u = votes([p] * 3, 0.05, [[0, 0]] * 3)
        self.assertEqual(int((classify(g, o, u) == OCCUPIED).sum()), 1)

    def test_conflicts(self):
        g = np.array([0, 4, 20, 4, 4])
        self.assertEqual(
            classify(g, np.array([0, 0, 4, 2, 0]), np.array([0, 0, 0, 0, 8])).tolist(),
            [UNKNOWN, FREE, OCCUPIED, UNKNOWN, UNKNOWN],
        )
        self.assertLess(0.25, 1 - UNKNOWN / 255)
        self.assertGreater(0.65, 1 - UNKNOWN / 255)

    def test_near_low_hit_is_ambiguous(self):
        scan = np.array([[0.52, 0.04, 0.15]])
        _, g, o, u = votes([scan] * 4, 0.05, [[0, 0]] * 4)
        self.assertTrue((classify(g, o, u) == UNKNOWN).all())
        self.assertEqual(u.max(), 4)
