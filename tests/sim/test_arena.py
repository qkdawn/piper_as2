from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.arena import Arena, SURVEY, DT


class NavigationPlant(unittest.TestCase):
    def test_imu_rays_and_dynamic_contact(self):
        a = Arena()
        np.testing.assert_allclose(a.scan()[::45], [3., 3., 1.68, 3.])
        self.assertAlmostEqual(a.d.sensordata[8], 9.81)
        with self.assertRaises(ValueError):
            a.obstacle([.1, 0.])
        a.obstacle([1.2, 0.])
        self.assertAlmostEqual(a.scan()[90], .86)
        for _ in range(16):
            a.step([.7, 0, 0])
        self.assertGreater(a.contacts, 0)
        self.assertLess(a.d.qpos[0], .48)
        a.obstacle(None)
        self.assertGreater(a.scan()[90], 1.)
        with self.assertRaises(ValueError):
            a.step([2, 0, 0])

    def test_survey_and_sensor_integration(self):
        a, p = Arena(), list(SURVEY)
        for _ in range(250):
            a.step(a.survey(p))
        self.assertFalse(p)
        self.assertEqual(a.contacts, 0)
        self.assertGreater(a.travel, 17)
        self.assertAlmostEqual(a.d.time, 250*DT)
        np.testing.assert_allclose(a.odom, a.d.qpos, atol=.001)
        a.step([.4, 0., 1.])
        self.assertGreater(a.d.sensordata[5], .1)
        self.assertLess(a.d.qpos[2], DT)
