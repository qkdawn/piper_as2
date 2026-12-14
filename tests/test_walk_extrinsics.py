import sys
from pathlib import Path
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"script/experiments"))
from walk_extrinsics import calibrate, floor_observation


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.rotation = np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]])
        self.translation = np.array([.2, -.03, .08])
        x = np.random.default_rng(24).uniform(-1., 1., (10, 3))
        y = x @ self.rotation.T + self.translation
        pairs = [dict(id=i, lidar=a.tolist(), base=b.tolist()) for i,(a,b) in enumerate(zip(x,y))]
        self.data = dict(parent="base_link", child="hesai_lidar", units="m", fit=pairs[:6], holdout=pairs[6:])

    def test_sensor_to_base_direction(self):
        result = calibrate(self.data, .001)
        m = np.array(result["base_T_lidar"])
        np.testing.assert_allclose(m[:3, :3], self.rotation, atol=1e-10)
        np.testing.assert_allclose(m[:3, 3], self.translation, atol=1e-10)
        self.assertLess(result["holdout"]["max_m"], 1e-10)

    def test_reject_wrong_scale_or_frame(self):
        for key, value in (("parent","map"),("units","mm"),("child","base_link")):
            with self.assertRaises(ValueError):
                calibrate({**self.data, key:value}, .01)

    def test_reject_reused_targets(self):
        self.data["holdout"][0] = dict(self.data["fit"][0], id=40)
        with self.assertRaises(ValueError):
            calibrate(self.data, .01)

    def test_bad_holdout(self):
        self.data["holdout"][0]["base"][0] += .05
        with self.assertRaises(ValueError):
            calibrate(self.data, .01)

    def test_collinear(self):
        for i, row in enumerate(self.data["fit"]):
            row["lidar"] = [i, 0, 0]
        with self.assertRaises(ValueError):
            calibrate(self.data, .01)

    def test_floor_not_base(self):
        p = np.random.default_rng(31).uniform(-1., 1., (1000, 3))
        p[:, 1] = -.40
        obs = floor_observation(p, [0., 9.81, 0.])
        self.assertAlmostEqual(obs["height_m"], .40)
        self.assertNotIn("base_T_lidar", obs)
        with self.assertRaises(ValueError):
            floor_observation(p, [0., 0., 0.])
