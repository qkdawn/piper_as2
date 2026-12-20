"""Display telemetry only, without ROS or a robot."""
import base64
from math import pi
from types import SimpleNamespace as NS
import unittest
import zlib

from onboard.navigation.mission.nav_diagnostics import LocalView, encode_grid


class LayerTests(unittest.TestCase):
    def test_grid_palette_and_bounds(self):
        grid = NS(info=NS(width=5, height=1), data=bytes([0, 1, 99, 100, 255]))
        self.assertEqual(zlib.decompress(base64.b64decode(encode_grid(grid))), bytes(range(5)))
        grid.info.width = 6
        self.assertIsNone(encode_grid(grid))

    def test_dense_terrain_preserves_palette_and_payload_limit(self):
        import random
        rng = random.Random(42)
        palette = bytes([0, 1, 99, 100, 255])
        cells = b''.join(bytes([rng.randrange(5)]) * 6 for _ in range(10417))[:62500]
        grid = NS(info=NS(width=250, height=250), data=bytes(palette[i] for i in cells))
        self.assertGreater(len(zlib.compress(cells, 3)), 5400)
        packet = encode_grid(grid)
        self.assertLessEqual(len(packet), 7200)
        self.assertEqual(zlib.decompress(base64.b64decode(packet)), cells)
        grid.data = bytes(rng.choice(palette) for _ in range(62500))
        self.assertIsNone(encode_grid(grid))

    def test_transform_and_goal_freshness(self):
        view = LocalView.__new__(LocalView)
        view.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=10100000000)))
        view.project = lambda frame: (3, 4, pi/2)
        stamp = NS(sec=10, nanosec=0)
        header = NS(stamp=stamp, frame_id='odom')
        point = NS(pose=NS(position=NS(x=1., y=2.)))
        view.trajectory = NS(header=header, points=[point, point])
        pose = NS(position=point.pose.position, orientation=NS(w=1, x=0, y=0, z=0))
        view.grid = NS(header=header, info=NS(width=1, height=1, resolution=.02, origin=pose),
                       data=bytes([100]))
        result = view.snapshot((10, 0))
        self.assertEqual(result['grid']['origin'], [1., 5.])
        self.assertEqual(result['grid']['yaw'], pi/2)
        self.assertEqual(result['trajectory']['points'][0], [1., 5.])
        for goal in (None, (10, 1)):
            self.assertNotIn('trajectory', view.snapshot(goal))
        stamp.sec = 8
        self.assertEqual(view.snapshot((7, 0)), {})
