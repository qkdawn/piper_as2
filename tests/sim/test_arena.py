from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.arena import Arena, SURVEY, DT
from as2_localization.as2 import LENGTH, WIDTH, HEIGHT, MASS, RADIUS
from as2_localization.approach import allow_lateral, arrival_yaw


class NavigationPlant(unittest.TestCase):
    def test_imu_rays_and_dynamic_contact(self):
        a = Arena()
        np.testing.assert_allclose(2*a.model.geom_size[a.model.body_geomadr[a.base]], [LENGTH, WIDTH, HEIGHT])
        self.assertAlmostEqual(a.model.body_mass[a.base], MASS)
        self.assertGreater(RADIUS, np.hypot(LENGTH, WIDTH)/2)
        np.testing.assert_allclose(a.scan()[::45], [3., 3., 1.68, 3.])
        self.assertAlmostEqual(a.d.sensordata[8], 9.81)
        with self.assertRaises(ValueError):
            a.obstacle([.1, 0.])
        a.obstacle([1.2, 0.])
        self.assertAlmostEqual(a.scan()[90], .86)
        for _ in range(16):
            a.step([.7, 0, 0])
        self.assertGreater(a.contacts, 0)
        self.assertAlmostEqual(a.d.qpos[0], 1.2 - .34 - LENGTH/2, delta=.005)
        a.obstacle(None)
        self.assertGreater(a.scan()[90], 1.)
        with self.assertRaises(ValueError):
            a.step([2, 0, 0])

    def test_survey_and_sensor_integration(self):
        a, p = Arena(), list(SURVEY)
        for _ in range(580):
            command = a.survey(p)
            self.assertEqual(command[1], 0.)
            self.assertGreaterEqual(command[0], 0.)
            a.step(command)
        self.assertFalse(p)
        self.assertEqual(a.contacts, 0)
        self.assertGreater(a.travel, 17)
        self.assertAlmostEqual(a.d.time, 580*DT)
        np.testing.assert_allclose(a.odom, a.d.qpos, atol=.001)
        before = a.d.qpos[2]
        a.step([.4, 0., 1.])
        self.assertGreater(a.d.sensordata[5], .1)
        self.assertLess(a.d.qpos[2]-before, DT)

    def test_approach_heading_and_lateral_window(self):
        path = [(0., 0.), (2., 0.), (2., .5), (2., .6), (2., .6)]
        self.assertAlmostEqual(arrival_yaw(path, 0.), np.pi/2)
        self.assertEqual(arrival_yaw([(1., 0.)], .8), .8)
        p = (0., 0., 0.)
        target = (3., 0., 0.)
        self.assertFalse(allow_lateral(p, target, [.7, .7], [np.pi, np.pi/2], False))
        self.assertTrue(allow_lateral(p, target, [.7], [0.], False))
        self.assertTrue(allow_lateral(p, (.3, 0.), [3.], [0.], False))
        self.assertTrue(allow_lateral(p, (.49, 0.), [3.], [0.], True))
        self.assertFalse(allow_lateral(p, (.49, 0.), [3.], [0.], False))
