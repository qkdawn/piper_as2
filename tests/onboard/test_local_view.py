"""Display telemetry only, without ROS or a robot."""
import base64
from math import pi
from types import SimpleNamespace as NS
import struct
import unittest
import zlib

from onboard.navigation.mission.nav_diagnostics import LocalView, encode_grid, display_cloud, display_fan, scan_layers


class LayerTests(unittest.TestCase):
    def test_cylinder_probes_use_native_result_and_expire_without_a_goal(self):
        model = NS(header=NS(stamp=NS(sec=10, nanosec=0),frame_id='odom'),
                   points=[NS(x=1.,y=2.+d,z=.4) for d in (.2425,-.2425)],
                   channels=[NS(name=k,values=v) for k,v in
                             dict(hit=[1,0],radius=[.39]*2,up=[.1]*2,down=[.4]*2).items()])
        def snapshot(now):
            state = {}
            scan_layers(state, {}, [], now*10**9, None, (-2.,1.,0.,-pi/2), None, model)
            return state.get('cylinders')
        self.assertEqual(snapshot(11)['probes'], [[.2425,0.,.4],[-.2425,0.,.4]])
        self.assertEqual(snapshot(11)['hits'], [1,0])
        self.assertIsNone(snapshot(12))
        model.channels[0].values = [-1,0]
        self.assertEqual(snapshot(11)['hits'], [-1,0])
        model.channels[0].values = [0]
        self.assertIsNone(snapshot(11))

    def test_display_samples(self):
        import numpy as np
        points = np.array([[.2, -.1, .3], [4., 0., 0.], [0., np.nan, 1.]])
        self.assertEqual(struct.unpack('<6h', base64.b64decode(display_cloud(points))),
                         (20, -10, 30, 380, 10, -30))
        marker = NS(ns='Candidate Trajectories', type=4, action=0, header=True,
                    color=NS(r=1., g=0., b=1.), points=[NS(x=0, y=0), NS(x=1, y=0)])
        data = display_fan([marker, NS(ns='other')], (.1, 0, pi/2))
        self.assertEqual(struct.unpack('<BBBBhhhh', base64.b64decode(data)),
                         (255, 0, 255, 2, 100, 0, 100, 1000))

    def test_dense_cloud_has_no_fixed_sample_count(self):
        import numpy as np
        x, y = np.mgrid[-40:40,-35:35]
        points = np.column_stack([x.ravel(), y.ravel(), np.zeros(x.size)])*.1
        packet = display_cloud(np.vstack([points, points]))
        delta = np.frombuffer(base64.b64decode(packet), '<i2').reshape(-1, 3)
        np.testing.assert_array_equal(np.cumsum(delta, axis=0), np.rint(points*100))

    def test_attempts_respect_goal_and_grid_freshness(self):
        import numpy as np
        h = NS(stamp=NS(sec=10,nanosec=0), frame_id='odom')
        attempt = NS(header=h, channels=[NS(name='stage',values=[0,1,3,4])],
                     points=[NS(x=1,y=2,z=.4)]*4)
        grid = NS(header=h, width=1)
        def snapshot(goal, now=11):
            view = {}
            scan_layers(view, {'occupied':grid}, [attempt], now*10**9, goal,
                        (1.,2.,-.1,pi/2), lambda _: np.array([[1.,2.,.4]]))
            return view
        view = snapshot((10,0))
        stages = view['attempts'][0]['stages']
        self.assertEqual(set(stages), {'0','1','3','4'})
        self.assertEqual(stages['3'],view['occupied']['data'])
        self.assertEqual(struct.unpack('<3h',base64.b64decode(stages['3'])),(-100,300,30))
        self.assertNotIn('attempts',snapshot(None))
        self.assertNotIn('attempts',snapshot((10,1)))
        self.assertEqual(snapshot((10,0),12),{})

    def test_grid_palette_and_bounds(self):
        grid = NS(info=NS(width=5, height=1), data=bytes([0, 1, 99, 100, 255]))
        self.assertEqual(zlib.decompress(base64.b64decode(encode_grid(grid))), bytes(range(5)))
        grid.info.width = 6
        self.assertIsNone(encode_grid(grid))

    def test_dense_terrain_preserves_palette_without_packet_cutoff(self):
        import random
        rng = random.Random(42)
        palette = bytes([0, 1, 99, 100, 255])
        cells = b''.join(bytes([rng.randrange(5)]) * 6 for _ in range(10417))[:62500]
        grid = NS(info=NS(width=250, height=250), data=bytes(palette[i] for i in cells))
        self.assertGreater(len(zlib.compress(cells, 3)), 5400)
        packet = encode_grid(grid)
        self.assertEqual(zlib.decompress(base64.b64decode(packet)), cells)
        grid.data = bytes(rng.choice(palette) for _ in range(62500))
        packet = encode_grid(grid)
        self.assertGreater(len(packet), 7200)
        self.assertEqual(zlib.decompress(base64.b64decode(packet)),
                         bytes(palette.index(i) for i in grid.data))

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
