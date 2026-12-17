"""Reference path persistence and progress, independent of ROS and MuJoCo."""
import json
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.teaching import Teaching, advance


class TeachingTest(unittest.TestCase):
    def test_height_time_and_stops_survive_reload(self):
        t = Teaching()
        pose = np.eye(4)
        for i in range(5):
            pose[2, 3] = .13*i
            t.observe(1000000000+i*100000000, pose)
            if i == 1:
                t.mark(2.5)
        route = json.loads(json.dumps(t.export("digest")))
        self.assertEqual(route["map"], "digest")
        self.assertEqual(route["keys"], [0, 1, 3, 4])
        self.assertEqual(route["stops"], {"1": 2.5})
        self.assertEqual(route["samples"][-1], [.4, 0., 0., .52, 0., 0., 0.])

    def test_detour_does_not_jump_across_a_stop_or_loop(self):
        path = [[x, 0., 0.] for x in (0., .3, .6, .9, 1.2, .9, .6, .3, 0.)]
        self.assertEqual(advance(path, 1, 4, [.9, 0.], 1.), 4)
        self.assertEqual(advance(path, 1, 2, [.9, 0.], 1.), 1)
        self.assertEqual(advance(path, 1, 8, [0., 0.], .5), 1)

    def test_overlapping_floors(self):
        path = [[0., 0., 0.], [.3, 0., 0.], [.6, 0., 0.]]
        self.assertEqual(advance(path, 0, 2, [.3, 0., 2.4], 1.), 0)
        self.assertEqual(advance(path, 0, 2, [.3, 0., .01], 1.), 2)

    def test_invalid_marks(self):
        t = Teaching()
        with self.assertRaises(ValueError):
            t.mark(1.)
        t.observe(0, np.eye(4))
        for delay in (-1., float("nan")):
            with self.assertRaises(ValueError):
                t.mark(delay)
