import math
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ros2_ws/src/as2_localization"))
from as2_localization.geometry import Odometry, body_twist, footprint, planar, project, transform
from as2_localization.registration import benchmark, match


class LocalizationTests(unittest.TestCase):
    def test_tf_ownership_and_synthetic_scanner(self):
        from as2_localization.fixture import validate, series
        pairs = [("map->odom", "slam_toolbox"), ("odom->base_footprint", "offline_adapter")]
        self.assertEqual(validate("mapping", pairs)["map->odom"], "slam_toolbox")
        for mode, assignments in (("mapping", pairs+[("map->odom", "amcl")]),
                                  ("localization", pairs), ("other", pairs)):
            with self.assertRaises(ValueError):
                validate(mode, assignments)
        frames = list(series())
        self.assertEqual(len(frames), 41)
        self.assertIsNone(frames[0][1])
        self.assertGreater(frames[1][1][0], .1)
        for pose, velocity, scan in frames:
            self.assertTrue(np.isfinite(scan["ranges"]).all())
            self.assertEqual(scan["ranges"].shape, (360,))
        self.assertAlmostEqual(frames[0][2]["ranges"][180], 1.1, places=5)
        self.assertAlmostEqual(next(series((.4,.2)))[2]["ranges"][180], .7, places=5)

    def test_split_pitch_yaw_and_lever_arm(self):
        m = planar(1, 2, math.pi/2) @ transform([0, 0, .6], [0, .5, 0, math.sqrt(.75)])
        flat, body = footprint(m)
        np.testing.assert_allclose(flat @ body, m, atol=1e-10)
        np.testing.assert_allclose(body[:3, 3], [0, 0, .6], atol=1e-10)
        linear, angular = body_twist(flat, planar(1, 0, 0), [0, 2, 0], [0, 0, 1])
        np.testing.assert_allclose(linear, [2, 1, 0], atol=1e-9)
        np.testing.assert_allclose(angular, [0, 0, 1])
        with self.assertRaises(ValueError):
            transform([0]*3, [0]*4)

    def test_difference_is_in_child_frame_and_expires(self):
        odom = Odometry(np.eye(4))
        yaw = math.pi / 2
        self.assertIsNone(odom.observe(1, planar(0, 0, yaw))[2])
        np.testing.assert_allclose(odom.observe(100000001, planar(0, .1, yaw))[2],
                                   [1, 0, 0], atol=1e-9)
        with self.assertRaises(ValueError):
            odom.observe(1, np.eye(4))
        self.assertIsNone(odom.observe(900000000, np.eye(4))[2])
        self.assertAlmostEqual(odom.observe(1000000000, planar(0, 0, .1))[2][2], 1)

    def test_tilt_self_filter_and_nearest(self):
        cloud = [[1, 0, 0], [2, 0, 0], [.2, 0, 0], [0, 1, 0], [0, 0, -2],
                 [-1, 0, 0], [math.nan, 0, 0]]
        mount = transform([0, 0, .5], [.5, 0, 0, math.sqrt(.75)])
        opt = dict(height=[.2, .8], distance=[.05, 8], self_box=[-.4, -.2, .4, .2])
        r = project(cloud, mount, **opt)["ranges"]
        self.assertEqual(np.isfinite(r).sum(), 2)
        self.assertEqual((r[0], r[360]), (1, 1))
        with self.assertRaises(ValueError):
            project(cloud, mount, **opt, bins=0)

    def test_icp_with_shuffle_and_noise(self):
        report = benchmark()
        self.assertLess(report["rmse_m"], .002)
        self.assertLess(report["closure_m"], .002)
        self.assertLess(abs(report["closure_yaw_rad"]), .001)
        with self.assertRaises(ValueError):
            match(np.ones((30, 2)), np.ones((30, 2)))
