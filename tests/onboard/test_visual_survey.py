"""Offline camera-to-RTAB projection contracts. No ROS or robot connection."""
import unittest

import numpy as np

from onboard.mapping.fastlio.visual_survey import Camera, compensated_mount, project


class VisualSurveyTest(unittest.TestCase):
    def test_nearest_optical_z_after_translation_and_invalid_pixels(self):
        image = np.full((3, 3, 3), [5, 10, 20], np.uint8)
        field = np.ones((3,3), bool)
        field[1,2] = False
        # Two hits on one ray, one behind the lens and one outside the rectified image.
        scan = np.array([[1,0,3], [1,0,1], [1,0,-1], [2,0,1]], float)
        transform = np.eye(4)[:3]
        transform[0,3] = 1
        depth, colors = project(scan, image, transform, [1,1,1,1], field)
        self.assertEqual(depth.sum(), 1)
        self.assertEqual(depth[1,1], 1)
        self.assertEqual(colors[:,3].tolist(), [0,1,0,0])
        self.assertEqual(colors[1,:3].tolist(), [5,10,20])

    def test_clock_offset_sign_and_missing_frame(self):
        camera = Camera.__new__(Camera)
        camera.clock = None
        camera.times = [100, 200]
        camera.doc = dict(offset_ns=20, max_skew_ns=5)
        self.assertEqual(camera.match(216), (200, 4))
        self.assertEqual(camera.match(125), (100, -5))
        with self.assertRaisesRegex(ValueError, "Camera skew"):
            camera.match(226)

    def test_online_clock_and_interpolated_optical_center(self):
        # Deliberately use Unix nanoseconds, a nonzero lever arm and a rotating body.
        start = 1797613972115154744
        end = start+100_000_000
        q = np.sqrt(.5)
        poses = [[start,0,0,0,0,0,0,1], [end,1,0,0,0,0,q,q]]
        camera = Camera.__new__(Camera)
        camera.clock = dict(offset_ns=-20_000_000)
        camera.doc = dict(offset_ns=0, max_skew_ns=50_000_000)
        camera.times = [start+19_999_999, start+70_000_000]
        # The closer frame lies before the first known pose after clock correction.
        pts, residual = camera.match(start, poses)
        self.assertEqual((pts,residual), (start+70_000_000,50_000_000))
        mount = np.eye(4)
        mount[0,3] = .1
        forward = compensated_mount(mount, poses, start, start+residual)
        np.testing.assert_allclose(forward[:3,3], [.5+.1*q,.1*q,0], atol=1e-9)
        np.testing.assert_allclose(forward[:3,0], [q,q,0], atol=1e-9)
        backward = compensated_mount(mount, poses, end, end-residual)
        np.testing.assert_allclose(backward[:3,3], [.1*q,.5-.1*q,0], atol=1e-9)
        with self.assertRaises(ValueError):
            compensated_mount(mount, poses, end, end+1)
