"""Map integrity and visibility, using only timed observation coordinates."""
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.lio_map import Survey, save_cloud, load_cloud, TAG, PCD, RESOLUTION
from as2_localization.as2 import HEIGHT


class CloudMaps(unittest.TestCase):
    def test_scan_rounding(self):
        from as2_localization.lio_map import scan_time_ns
        for error in (-5000000, -3, -2, -1, 0, 1, 2, 3):
            target = 15295000000
            self.assertEqual(scan_time_ns(target + error, 14.295),
                             target if abs(error) <= 2 else target + error)

    def test_stationary_handoff(self):
        from types import SimpleNamespace
        from as2_localization.lio_map import SurveyHandoff
        plant = SimpleNamespace(d=SimpleNamespace(time=20.))
        pose = (1., 2., .1)
        for other, scene, digest, stopped in ((None, "a", "x", True), (plant, "b", "x", True),
                                               (plant, "a", "y", True), (plant, "a", "x", False)):
            token = SurveyHandoff(plant, "a", "x", pose)
            self.assertIsNone(token.consume(other, scene, digest, stopped))
            self.assertIsNone(token.consume(plant, "a", "x", True))
        token = SurveyHandoff(plant, "a", "x", pose)
        self.assertEqual(token.consume(plant, "a", "x", True), pose)
        self.assertIsNone(token.consume(plant, "a", "x", True))
        token = SurveyHandoff(plant, "a", "x", pose)
        plant.d.time += .1
        self.assertIsNone(token.consume(plant, "a", "x", True))


    def test_visible_space_stops_at_first_hit(self):
        survey = Survey()
        xyz = np.array([[2., 0, .1], [3., 0, .1], [1., 0, -HEIGHT/2]], np.float32)
        self.assertTrue(survey.add([0., 0., 0.], xyz, HEIGHT/2))
        self.assertFalse(survey.add([0., 0., 0.], xyz, HEIGHT/2))
        x, y = -survey.origin
        row = survey.pixels()[y, x:]
        self.assertEqual(row[round(1/RESOLUTION)], 0)
        self.assertEqual(row[round(2/RESOLUTION)], 100)
        self.assertEqual(row[round(3/RESOLUTION)], -1)
        survey.add([15., -12., np.pi/2], xyz, HEIGHT/2)
        x, y = -survey.origin
        self.assertEqual(survey.pixels()[y, x+40], 100)
        self.assertEqual(survey.pixels()[y-200, x+300], 100)
        self.assertEqual(len(survey.cloud()), 6)

    def test_upper_landing_uses_local_obstacle_band_and_preserves_pcd_height(self):
        returns = np.array([[1., 0., -.342], [2., 0., .1], [3., 0., .5]], np.float32)
        flat = Survey()
        pose = [31., 0., 0.]
        self.assertTrue(flat.add(pose, returns, .342))
        for z in (2.7, -2.7):
            elevated = Survey()
            xyz = returns.copy()
            xyz[:, 2] += z
            self.assertTrue(elevated.add(pose, xyz, .342, sensor_z=z))
            np.testing.assert_array_equal(elevated.origin, flat.origin)
            np.testing.assert_array_equal(elevated.pixels(), flat.pixels())
            np.testing.assert_allclose(np.sort(elevated.cloud()[:, 2]), np.sort(xyz[:, 2]))

    def test_binary_cloud_is_bound_to_nav2_map(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            xyz = np.random.default_rng(1).normal(size=(256, 3)).astype(np.float32)
            digest = save_cloud(root, xyz)
            (root/"room.yaml").write_text(TAG+digest+"\nimage: room.pgm\n")
            np.testing.assert_array_equal(load_cloud(root), xyz)
            (root/PCD).write_bytes((root/PCD).read_bytes()[:-1])
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                load_cloud(root)
