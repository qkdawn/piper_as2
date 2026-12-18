from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.recorded_obstacles import configure, endpoints


def project(points, heights, yaw=0.):
    return endpoints(np.array(points, float), np.array(heights), yaw, 180, .27, 12., 6.,
                     (-.03, .065), (.065, .62))


class Observations(unittest.TestCase):
    def test_no_clearing_through_obstacle_or_missing_returns(self):
        points = [[1, .01, 0], [2, 0, 0], [3, 0, 0], [.5, 0, 0], [0, 1, 0], [0, 7, 0]]
        hits, floor = project(points, [.065, .62, 0, 0, np.nan, 0])
        np.testing.assert_allclose(hits, [[1, .01]])
        np.testing.assert_allclose(floor, [[.5, 0]])

    def test_actual_bearing_and_rotated_sensor(self):
        hits, floor = project([[.01, 3, 0], [-1, 0, 0]], [.3, 0], np.pi/2)
        np.testing.assert_allclose(hits, [[3, -.01]])
        np.testing.assert_allclose(floor, [[0, 1]], atol=1e-12)

    def test_empty_and_invalid_ranges(self):
        hits, floor = project([[0, 0, 0], [0, 1, 0], [1, 0, 0]], [0, np.nan, -.2])
        self.assertEqual((len(hits), len(floor)), (0, 0))

    def test_ground_only_clears_and_collision_monitor_is_untouched(self):
        params = dict(collision_monitor={"topic": "/scan"})
        for key in ("global_costmap", "local_costmap"):
            params[key] = {key: {"ros__parameters": dict(obstacle_layer=dict(
                scan=dict(topic="/scan", marking=True, clearing=True, raytrace_max_range=12.)))}}
        configure(params)
        for key in ("global_costmap", "local_costmap"):
            obs = params[key][key]["ros__parameters"]["obstacle_layer"]
            self.assertTrue(obs["scan"]["marking"])
            self.assertFalse(obs["ground"]["marking"])
            self.assertTrue(obs["ground"]["clearing"])
            self.assertEqual(obs["ground"]["raytrace_max_range"], 12.)
        self.assertEqual(params["collision_monitor"]["topic"], "/scan")

    def test_indoor_observations_preserve_unknown_and_keepout_filters(self):
        from as2_localization.sim_terrain import configure
        params = {"collision_monitor": {"scan": "independent"}}
        for key in ("global_costmap", "local_costmap"):
            params[key] = {key: {"ros__parameters": dict(
                filters=["keepout"], plugins=["static_layer", "obstacle_layer", "inflation_layer"],
                obstacle_layer=dict(scan=dict(topic="/scan", marking=True, clearing=True)))}}
        configure(params)
        for key in ("global_costmap", "local_costmap"):
            layer = params[key][key]["ros__parameters"]
            self.assertEqual(layer["filters"], ["keepout"])
            self.assertTrue(layer["track_unknown_space"])
            self.assertEqual(layer["obstacle_layer"]["combination_method"], 0)
            self.assertIn("static_layer", layer["plugins"])
        self.assertEqual(params["collision_monitor"]["scan"], "independent")
