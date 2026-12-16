"""The simulated speed envelope belongs to the plant, not the UI."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.sport import SportModes


class SportModeTests(unittest.TestCase):
    def test_gait_and_speed_are_independent_of_move(self):
        modes = SportModes()
        modes.configure(dict(op="SwitchGait", data=2, revision=1), True)
        modes.configure(dict(op="SpeedLevel", data=0, revision=2, limits=[.12, .08, .25]), True)
        self.assertEqual(modes.move([.1, 0, .2]), (.1, 0., .2))
        self.assertEqual(modes.move([.24, 0, -.5]), (.12, 0., -.25))
        x, y, _ = modes.move([-.24, .16, 0])
        self.assertAlmostEqual(math.hypot(x/.12, y/.08), 1.)
        self.assertAlmostEqual(x/y, -1.5)
        modes.configure(dict(op="SpeedLevel", data=1, revision=3, limits=[.48, .24, .85]), True)
        self.assertEqual(modes.move([.24, 0, -.5]), (.24, 0., -.5))
        self.assertEqual(modes.state(False)["fsm_id"], 5)

    def test_rejected_switch_does_not_change_the_reported_mode(self):
        modes = SportModes()
        modes.configure(dict(op="SwitchGait", data=1, revision=4), False)
        self.assertEqual(modes.state(False)["revision"], 4)
        self.assertEqual(modes.state(False)["fsm_id"], 3)
        self.assertEqual(modes.state(True)["fsm_id"], 1)
