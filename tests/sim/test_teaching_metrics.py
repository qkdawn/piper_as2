"""Control timing includes missed ticks inside an active segment, never a user pause."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws"))
from score_teaching import control_stats, initial_registration, stop_stats


class TeachingMetrics(unittest.TestCase):
    def test_first_ready_observation_wraps_heading_and_excludes_later_tracking(self):
        self.assertEqual(initial_registration([dict(phase="localizing")]), {})
        first = dict(phase="ready", localized=True, origin="global", sinceLaunch=7.,
                     truth=[1., 0., np.pi-.01], pose=[1.02, 0., -np.pi+.01])
        data = initial_registration([first, dict(first, pose=[2.,0.,0.])])
        self.assertAlmostEqual(data["initialErrorCm"], 2.)
        self.assertAlmostEqual(data["initialYawDeg"], np.rad2deg(.02))
        self.assertEqual(data["initialSource"], "global")
        self.assertEqual(data["readySeconds"], 7.)

    def test_gap_pause_and_duplicate(self):
        trace = [dict(stamp=i, phase="paused" if i == 4 else "running") for i in range(7)]
        commands = [dict(stamp=i, source=t*1_000_000, dispatch=(t+5)*1_000_000)
                    for i,t in [(0,0), (1,100), (3,300), (3,305), (5,900), (6,1000)]]
        data = control_stats(trace, dict(commands=commands, planningMs=[2., 4.]))
        self.assertEqual((data["missing"], data["duplicates"]), (1, 1))
        self.assertEqual(data["source"]["maxMs"], 200)
        self.assertEqual(data["dispatch"]["over120"], 1)
        self.assertEqual(data["planning"]["meanMs"], 3)

    def test_retry_catches_missing_and_stale_drive(self):
        trace = [dict(stamp=i, phase="running", retrying=True, cmd=[i,0,0]) for i in range(2)]
        commands = [dict(stamp=0, source=1, dispatch=2, twist=[0,0,0])]
        stats = control_stats(trace, dict(commands=commands, planningMs=[]))
        self.assertEqual((stats["retryFrames"], stats["retryOutputs"]), (2, 1))
        self.assertEqual((stats["retryNonzero"], stats["retryDriveNonzero"]), (0, 1))

    def test_stop_distinguishes_detection_and_braking(self):
        trace = [dict(stamp=i, frame=i, phase="running" if i < 3 else "blocked",
                      wall=i/10, speed=.3 if i < 3 else 0., disconnect=i==1, note="timeout")
                 for i in range(1, 5)]
        samples = np.zeros((80, 22))
        samples[59:, 0] = .06
        samples[65, 0] = .07
        data = dict(commands=[dict(stamp=3, twist=[0,0,0]), dict(stamp=4, twist=[.1,0,0])])
        stop, = stop_stats(trace, samples, data)
        self.assertEqual(stop["detectionTicks"], 2)
        self.assertTrue(stop["zeroAtStop"])
        self.assertEqual(stop["nonzero"], 1)
        self.assertAlmostEqual(stop["fromFaultCm"], 7)
        self.assertAlmostEqual(stop["maxDisplacementCm"], 1)
