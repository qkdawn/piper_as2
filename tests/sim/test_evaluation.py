"""Navigation measurement contracts with no ROS or hardware access."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.evaluation import Evaluation


class Measurements(unittest.TestCase):
    def test_signed_motion_and_local_plan(self):
        run = Evaluation(4., [0., 0., 0.])
        for t in (4., 4.5):
            run.record(t, "nav", [0., .2, 0.])
        pose = [1., 1., -math.pi+.1]
        run.sample(4.5, [-.3, .4, -1.], pose, [[0, 0], [0, 0], [2, 0]], [15., 1.], .4)
        frame = run.report(pose, [1., 1., math.pi-.1], 3)
        metrics = frame["evaluation"]
        self.assertEqual(frame["commands"][-1], [.5, "actual", -.3, .4, -1.])
        self.assertAlmostEqual(metrics["yawErrorRad"], .2)
        for field, value in dict(controlHz=2., trackingRmseM=1., distanceM=.25, lateralM=.2,
                                 reverseM=.15, rotationRad=.5, peakAcceleration=1.,
                                 minScanClearanceM=.6, collisions=1).items():
            self.assertAlmostEqual(metrics[field], value)

    def test_feedback_accumulates_once_per_goal(self):
        run = Evaluation(0., [0.]*3)
        self.assertIsNone(run.report([0.]*3, None, 0)["evaluation"]["recoveries"])
        for goal, count in (("one", 0), ("one", 2), ("one", 2), ("two", 1)):
            run.feedback(goal, count)
        self.assertEqual(run.report([0.]*3, None, 0)["evaluation"]["recoveries"], 3)

    def test_unavailable_and_bounded(self):
        run = Evaluation(0., [0.]*3)
        for i in range(1, 110):
            run.sample(i, [0.]*3, [0.]*3, [], [15.], .4)
        frame = run.report([0.]*3, None, 0)
        self.assertEqual(frame["commandCount"], 109)
        self.assertLess(len(frame["commands"]), 109)
        for field in ("goalErrorM", "trackingRmseM", "minScanClearanceM", "controlHz", "controlP95Ms"):
            self.assertIsNone(frame["evaluation"][field])
