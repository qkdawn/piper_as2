"""Free-base scoring must distinguish intent from movement."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.physical_score import motion, rejection, STAND, summarize


class PhysicalScoreTest(unittest.TestCase):
    def setUp(self):
        self.data = np.zeros((1000, 22))
        self.data[:, 8:18:3] = 1
        self.applied = np.zeros((50, 3))

    def passed(self, commands=(), rejected=True, contacts=0):
        return rejection(motion(self.data), rejected, commands, self.applied, contacts, STAND)["passed"]

    def test_rejection_requires_zero_intent_at_each_stage(self):
        self.assertTrue(self.passed())
        self.assertFalse(self.passed(rejected=False))
        self.assertFalse(self.passed(contacts=1))
        for topic in ("cmd_vel_nav", "cmd_vel_smoothed", "cmd_vel"):
            self.assertFalse(self.passed([(1, topic, 0., .01, 0.)]))
        self.applied[4, 2] = .1
        self.assertFalse(self.passed())

    def test_drift_and_return(self):
        self.data[:, 0] = np.linspace(0, .01, len(self.data))
        self.assertFalse(self.passed())
        self.data[-1, 0] = 0
        self.assertFalse(self.passed())

    def test_contact_and_foot_motion(self):
        self.data[1, 8] = 0
        self.assertFalse(self.passed())
        self.data[1, 8] = 1
        self.data[:, 6] = np.linspace(0, .025, len(self.data))
        self.assertFalse(self.passed())

    def test_turn_wrap_and_settle(self):
        self.data[:, 5] = np.where(np.arange(1000)<400, 3.14, -3.14)
        self.applied[:5, 2] = .1
        report = summarize(self.data, self.applied)
        self.assertAlmostEqual(report["turnRad"], 2*np.pi-6.28)
        self.assertEqual(report["stops"][0]["delayS"], .1)


if __name__ == "__main__":
    unittest.main()
