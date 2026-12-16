import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws"))
from bench_cadence import cadence


class Cadence(unittest.TestCase):
    def test_only_station_boundaries_removed(self):
        leg = "Received a goal,\nAS2_MPPI_NS 42\nAS2_MPPI_NS 42\nReached the goal!\n"
        data = [[i, i*.1, t] for i, t in enumerate([0., .1, .2, 1.2, 1.4, 1.4])]
        stats = cadence(leg*2, data)
        self.assertEqual(stats["legIntervals"], [2, 2])
        self.assertEqual(stats["missedTicks"], 1)
        self.assertEqual(stats["duplicateStamps"], 1)
        self.assertEqual(stats["irregular"], 2)
        self.assertAlmostEqual(stats["activeHz"], 10.)
        self.assertIsNone(cadence(leg*2, data[:-1]))
        self.assertIsNone(cadence(leg, data))
        self.assertIsNone(cadence("", []))
