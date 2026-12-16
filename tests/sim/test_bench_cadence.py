import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws"))
from bench_cadence import cadence, udp6_delta, udp6_errors


class Cadence(unittest.TestCase):
    def test_udp_namespace_counters(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root:
            path = Path(root)/"snmp6"
            self.assertIsNone(udp6_errors(path))
            path.write_text("Udp6InErrors 35\nUdp6RcvbufErrors 21\n")
            self.assertEqual(udp6_delta(18, udp6_errors(path)), 3)
            self.assertEqual(udp6_delta(21, 21), 0)
            self.assertIsNone(udp6_delta(21, 0))
            self.assertIsNone(udp6_delta(None, 21))

    def test_only_station_boundaries_removed(self):
        leg = "Received a goal,\nAS2_MPPI_NS 42\nAS2_MPPI_NS 42\nReached the goal!\n"
        data = [[i, i*.1, t] for i, t in enumerate([0., .1, .2, 1.2, 1.4, 1.4])]
        stats = cadence(leg*2, data)
        self.assertEqual(stats["legIntervals"], [2, 2])
        self.assertEqual(stats["missedTicks"], 1)
        self.assertEqual(stats["duplicateStamps"], 1)
        self.assertEqual(stats["irregular"], 2)
        self.assertAlmostEqual(stats["activeHz"], 10.)
        cancelled = leg.replace("Reached the goal!", "Cancellation was successful. Stopping the robot.")
        self.assertEqual(cadence(cancelled + leg, data), stats)
        self.assertIsNone(cadence(leg*2 + "Received a goal,", data))
        self.assertIsNone(cadence(leg*2, data[:-1]))
        self.assertIsNone(cadence(leg, data))
        self.assertIsNone(cadence("", []))

    def test_stop_only_leg_requires_its_own_goal_and_command(self):
        idle = "Received a goal,\nReached the goal!\n"
        drive = "Received a goal,\nAS2_MPPI_NS 12\nReached the goal!\n"
        data = [[0, 0., 0.], [1, .1, .1], [1, .102, .1]]
        stats = cadence(drive + idle, data)
        self.assertEqual(stats["legIntervals"], [1, 0])
        self.assertEqual(stats["irregular"], 0)
        self.assertIsNone(cadence(idle, data[-1:]))
        self.assertIsNone(cadence(drive + idle, data[:-1]))
        self.assertIsNone(cadence(drive + "Reached the goal!", data))
