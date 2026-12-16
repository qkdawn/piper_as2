"""Offline checks on the planar plant. No navigation stack or hardware."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.arena import Arena
from as2_localization.as2 import CRUISE, LENGTH, PADDING, RADIUS, SIDESTEP, TURN, WIDTH, SWEEP_RADIUS
from as2_localization.envelope import sampled_footprint


class PlantGeometry(unittest.TestCase):
    def test_body_twist_matches_sensors_and_integrated_pose(self):
        for twist in ((CRUISE, 0, 0), (-CRUISE, 0, 0), (0, SIDESTEP, 0),
                      (CRUISE, -SIDESTEP, 0), (0, 0, TURN), (-CRUISE, SIDESTEP, -TURN)):
            with self.subTest(twist=twist):
                plant = Arena()
                for _ in range(15):
                    plant.step(twist)
                self.assertEqual(plant.contacts, 0)
                np.testing.assert_allclose(plant.odom, plant.d.qpos, atol=1.e-9, rtol=0)
                # World-frame inertia causes lag when the body rotates under drive.
                np.testing.assert_allclose(plant.d.sensordata[[0, 1, 5]], twist, atol=.07)

    def test_odometry_preserves_independent_frame_through_turn_and_stop(self):
        plant = Arena()
        plant.odom[:] = (1., -2., np.pi/2)
        for twist in [(.4, -.2, .9)]*8 + [(0., 0., 0.)]*4:
            plant.step(twist)
            x, y, angle = plant.d.qpos
            np.testing.assert_allclose(plant.odom, [1.-y, -2.+x, angle+np.pi/2], atol=1.e-9, rtol=0)

    def test_rotated_corridor_contact_boundary(self):
        for yaw in (0., np.pi/4, np.pi/2):
            span = 2*SWEEP_RADIUS
            self.assertLess(span, 2*RADIUS)
            for gap in (-.002, .002):
                half = (span + gap)/2
                walls = [(-2, half, 2, half+.1), (-2, -half-.1, 2, -half)]
                plant = Arena(SimpleNamespace(boxes=walls))
                plant.d.qpos[2] = yaw
                mj.mj_forward(plant.model, plant.d)
                self.assertEqual(plant.d.ncon > 0, gap < 0)

    def test_candidate_contains_nominal_body_and_charges_padding_once(self):
        box = np.array(sampled_footprint())
        self.assertTrue(np.all(np.abs(box) >= [LENGTH/2, WIDTH/2]))
        padded = np.abs(sampled_footprint(PADDING))
        np.testing.assert_allclose(padded, np.abs(box) + PADDING)
        self.assertLess(padded[:, 1].max(), RADIUS)
        self.assertGreater(np.linalg.norm(padded, axis=1).max(), RADIUS)
        for invalid in (-.01, np.nan, np.inf):
            with self.assertRaises(ValueError):
                sampled_footprint(invalid)
