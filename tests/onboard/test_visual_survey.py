"""Offline camera-to-RTAB projection contracts. No ROS or robot connection."""
import unittest

import numpy as np

from onboard.mapping.fastlio.visual_survey import Camera, project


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
        camera.times = [100, 200]
        camera.doc = dict(offset_ns=20, max_skew_ns=5)
        self.assertEqual(camera.match(216), (200, 4))
        self.assertEqual(camera.match(125), (100, -5))
        with self.assertRaisesRegex(ValueError, "Camera skew"):
            camera.match(226)
