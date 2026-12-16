"""Band selection and safety invariants for the Lyrical path smoother."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.clearance import center_path, refine


class Clearance(unittest.TestCase):
    def setUp(self):
        self.cost = np.full((18, 30), 99, np.int8)
        self.cost[8:10] = 90
        self.xy = np.array([[x, -.054] for x in np.arange(.2, 1.2, .05)])
        self.xy[[0, -1], 1] = .003
        self.origin = (0., -.45)

    def test_center_preserves_order_endpoints_and_reverse(self):
        adjusted = center_path(self.xy, self.cost, self.origin, .05)
        np.testing.assert_array_equal(adjusted[[0, -1]], self.xy[[0, -1]])
        self.assertLess(abs(adjusted[2:-2, 1]).max(), .003)
        self.assertLessEqual(np.linalg.norm(adjusted-self.xy, axis=1).max(), .075)
        np.testing.assert_allclose(center_path(self.xy[::-1], self.cost, self.origin, .05),
                                   adjusted[::-1], atol=1e-7)
        np.testing.assert_allclose(center_path(self.xy[:, ::-1], self.cost.T, self.origin[::-1], .05),
                                   adjusted[:, ::-1], atol=1e-7)

    def test_one_cell_gap_with_center_beyond_correction_limit(self):
        grid = self.cost.copy()
        grid[8] = 99
        path = self.xy.copy()
        path[1:-1, 1] = -.0715
        result = center_path(path, grid, self.origin, .05)
        self.assertAlmostEqual(result[5, 1], .0035)
        for blocked in (-1, 100):
            grid[8] = blocked
            np.testing.assert_array_equal(center_path(path, grid, self.origin, .05), path)

    def test_ambiguous_open_and_forbidden_cells(self):
        for obstacle in (-1, 100, 255, 0):
            grid = self.cost.astype(int)
            grid[7] = obstacle
            if obstacle == 0:
                grid[:7] = 0
            np.testing.assert_array_equal(center_path(self.xy, grid, self.origin, .05), self.xy)
        for grid in (np.zeros_like(self.cost), self.cost.copy()):
            grid[6] = 0
            np.testing.assert_array_equal(center_path(self.xy, grid, self.origin, .05), self.xy)

    def test_check_is_fail_closed(self):
        coords = [Obj(x=x, y=y) for x, y in self.xy]
        header = Obj(frame_id="map")
        path = Obj(header=header, poses=[Obj(pose=Obj(position=p)) for p in coords])
        info = Obj(width=30, height=18, resolution=.05,
                   origin=Obj(position=Obj(x=0., y=-.45)))
        grid = Obj(header=header, info=info, data=self.cost)
        for cost in (-1, 100, 99):
            self.cost[8:10, 4] = cost
            with self.assertRaises(ValueError):
                refine(path, grid, check=True)
            np.testing.assert_array_equal([[p.x, p.y] for p in coords], self.xy)
        self.cost[8:10, 4] = 90
        self.assertEqual(len(refine(path, grid, check=True)), len(coords))
        with self.assertRaises(ValueError):
            refine(path, None)
