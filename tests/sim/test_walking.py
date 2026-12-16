"""Contact-driven flat-floor regressions. No external base wrench or prescribed pose."""

import sys
import unittest
from pathlib import Path

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from simulation.mobile import Mobile
from simulation.piper_model import CACHE


@unittest.skipUnless(CACHE.is_dir(), "fetch PiPER assets first")
class Walking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.robot = Mobile(walking=True, pick=(3.0, 3.0, 0.49), place=(3.0, 4.0, 0.49))

    def test_drive_and_brake(self):
        s = self.robot
        m, d = s.model, s.data
        self.assertEqual(m.jnt_type[0], mj.mjtJoint.mjJNT_FREE)
        self.assertEqual(m.nu, 20)
        self.assertFalse(np.any(m.actuator_trnid[:, 0] == 0))
        for axis, velocity in [(0, 0.22), (0, -0.20), (1, 0.16), (1, -0.16), (2, 0.40), (2, -0.40)]:
            with self.subTest(axis=axis, velocity=velocity):
                s.reset()
                s.step(350)
                self.assertTrue(all(s.gait.contacts(d)))
                cmd = np.zeros(3)
                cmd[axis] = velocity
                lifted = np.zeros(4, dtype=bool)
                for _ in range(14):
                    s.drive(cmd)
                    for _ in range(5):
                        s.step(10)
                        clearance = d.geom_xpos[s.gait.feet, 2] - 0.028
                        lifted |= (clearance > 0.015) & np.logical_not(s.gait.contacts(d))
                        self.assertGreaterEqual(sum(s.gait.contacts(d)), 2)
                        self.assertGreater(d.body("base_link").xmat[8], np.cos(np.deg2rad(5)))
                        self.assertFalse(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
                        self.assertFalse(s.error, s.error)
                self.assertTrue(lifted.all())
                s.step(500)
                self.assertEqual(s.mode, "IDLE")
                self.assertTrue(all(s.gait.contacts(d)))
                self.assertLess(np.linalg.norm(d.qvel[:6]), 0.025)
                r = d.body("base_link").xmat
                pose = np.r_[d.qpos[:2], np.arctan2(r[3], r[0])]
                self.assertGreater(pose[axis] / velocity, 0.9)
                self.assertLess(max(abs(np.delete(pose, axis))), 0.16)

    def test_walking_transfer(self):
        s = Mobile(walking=True)
        s.step(300)
        s.command(dict(mode="AUTO"))
        carried = False
        payload = []
        for _ in range(1200):
            s.step(10)
            self.assertFalse(s.error, s.error)
            q = s.data.qpos[s.ik.pos]
            self.assertTrue(np.all((q >= s.ik.ranges[:, 0]) & (q <= s.ik.ranges[:, 1])))
            if s.task.phase == "transport":
                self.assertTrue(s.grip())
                payload.append((s.obj[1] - s.ee[1], s.obj[2], s.obj[1]))
                carried |= s.obj[2] > 0.54 and not all(s.gait.contacts(s.data))
            if s.mode == "IDLE":
                break
        self.assertTrue(carried)
        lateral, height, travel = np.array(payload).T
        self.assertLess(np.ptp(lateral), 0.001)
        self.assertLess(np.ptp(height), 0.008)
        self.assertLess(-np.minimum(np.diff(travel), 0).sum(), 0.025)
        self.assertEqual(s.task.phase, "done")
        self.assertLess(np.linalg.norm(s.obj - s.place), 0.02)
        self.assertGreater(s.data.qpos[0], 0.1)
        self.assertGreater(s.data.qpos[1], 0.1)
        self.assertFalse(s.grip())
