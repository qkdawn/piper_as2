"""Sensor-only regression cases. No ROS or motion required."""
from collections import deque
from types import SimpleNamespace
import unittest

import numpy as np

from onboard.perception.lidar.nav_map_stream import join
from onboard.perception.lidar.nav_terrain import fuse, level_rotation, project, verify_volume


class TerrainTests(unittest.TestCase):
    def setUp(self):
        self.mount = np.eye(4)
        self.mount[:3, 3] = [.3, 0, .4]
        body = np.eye(4)
        body[2, 3] = .3
        shapes = [('base', body, 'box', np.array([.2, .1, .2]))]
        self.model = SimpleNamespace(mount=self.mount, shapes=shapes,
                                     poses=lambda q: q or {'base': np.eye(4)},
                                     grids={}, pitch=.002)
        self.h = np.full((128, 128), np.nan)
        self.g = np.zeros((24, 128, 128), np.uint8)

    def terrain(self, q=None):
        return project(self.h, self.g, np.eye(3), self.mount, self.model, q)[0]

    def test_source_stamp_join_never_reuses_a_map(self):
        heights = deque([(10, 'old'), (100000, 'new')])
        grids = deque([(50000, 'other'), (100297, 'match')])
        volume = deque([(99999, 'vol')])
        self.assertEqual(list(join(heights, grids, volume)),
                         [((100000, 'new'), (100297, 'match'), (99999, 'vol'))])
        self.assertFalse(heights or grids or volume)

    def test_production_pair_without_volume(self):
        h, c = deque([(400, 'height')]), deque([(650, 'bits')])
        self.assertEqual(list(join(h, c)), [((400, 'height'), (650, 'bits'))])

    def test_moving_odom_origin_rotation_and_missing_volume(self):
        pose = np.eye(4)
        pose[:3, 3] = [5., 6., 2.]
        pose[:2, :2] = [[0, -1], [1, 0]]
        volume = np.zeros((38, 128, 128), np.uint8)
        volume[0, 1, 0] = volume[37, 127, 127] = 1
        self.g[10, 5, 12] = 1
        out, points, indices = fuse(self.g, volume, [5., 6., 2.], pose)
        self.assertEqual(np.argwhere(out).tolist(), [[10, 5, 12]])
        self.assertEqual(indices.tolist(), [[65, 63, 12]])
        np.testing.assert_allclose(points[0], [.075, -.025, .025])
        volume.fill(0)
        self.assertTrue(np.array_equal(fuse(self.g, volume, [5., 6., 2.], pose)[0], self.g))

    def test_volume_z_preserved_and_collision_only_cells_retained(self):
        self.h[64, 65] = -.375
        self.g[5, 64, 65] = self.g[9, 64, 66] = 1
        volume = np.zeros((38, 128, 128), np.uint8)
        volume[0, 0, 0] = 1
        # Actual height 5.1 cm. Snapping to the collision center makes it 7.5 cm.
        grid, info = verify_volume(self.h, self.g, volume, [.05, 0., -.374], np.eye(4),
                             self.mount, self.model, None)
        self.assertEqual(info['collisionOnly'], 1)
        self.assertEqual(grid[64, 65:67].tolist(), [0, 100])

    def test_no_free_from_sentinel_mesh_or_overhang(self):
        self.g[4, 64, 64:69] = 1
        self.h[64, 65:68] = -.375
        self.g[11, 64, 66] = 1
        self.g[20, 64, 67:69] = 1
        self.assertEqual(self.terrain()[64, 64:69].tolist(), [-1, 0, 100, 0, -1])

    def test_box_top_and_moving_leg(self):
        self.h[64, 65:67] = -.225
        self.g[7, 64, 65:67] = 1
        self.model.grids = {'leg': (np.ones((4, 4, 4), bool), np.array([.018, -.003, -.003]))}

        def poses(x):
            link = np.eye(4)
            link[:3, 3] = [x, .025, .175]
            return {'base': np.eye(4), 'leg': link}

        self.model.poses = poses
        self.assertEqual(self.terrain(.075)[64, 65:67].tolist(), [-1, 100])
        self.assertEqual(self.terrain(.125)[64, 65:67].tolist(), [100, -1])
        self.g.fill(0)
        self.assertTrue((self.terrain(.125) == -1).all())

    def test_floor_quantization_and_leg_shadow_do_not_create_lethal_cells(self):
        # AS2 in place: columns 3/4/5 and 3/5, 5 cm voxels. A nearby
        # lower floor sample used to turn a surface into a lethal cell.
        self.h[63, 64] = -.425
        self.h[64, 64:67] = -.325
        self.g[3:6, 64, 64] = 1
        self.g[[3, 5], 64, 65] = 1
        self.g[5, 64, 66] = 1
        self.assertEqual(self.terrain()[64, 64:67].tolist(), [-1, -1, 100])
        self.g[6, 64, 64:66] = 1
        self.assertEqual(self.terrain()[64, 64:66].tolist(), [100, 100])

    def test_footprint_is_not_a_blanket_mask(self):
        self.h[64, 64:67] = -.375
        self.g[4, 64, 64:67] = 1
        self.g[8, 64, 64] = 1
        self.g[5, 64, 65] = 1
        self.h[64, 65] = np.nan
        self.assertEqual(self.terrain()[64, 64:67].tolist(), [100, 100, 0])

    def test_articulated_clearance(self):
        self.g[15, 65, 65] = 1
        self.assertEqual(self.terrain()[65, 65], -1)
        raised = np.eye(4)
        raised[2, 3] = .7
        self.model.shapes = [('link', np.eye(4), 'box', np.array([.1, .1, .05]))]
        self.assertEqual(self.terrain({'link': raised})[65, 65], 100)

    def test_mesh_extends_above_urdf_primitive(self):
        self.g[15, 64, 72] = 1
        self.assertEqual(self.terrain()[64, 72], -1)
        self.model.grids = {'base': (np.ones((1, 1, 1), bool), np.array([0., 0., .56]))}
        self.assertEqual(self.terrain()[64, 72], 100)

    def test_supported_packet_pitch_and_clear_floor(self):
        self.h.fill(-.375)
        self.g[4] = 1
        grid, _ = project(self.h, self.g, np.eye(3), self.mount, self.model, None,
                          resolution=float(np.float32(.05)))
        self.assertTrue((grid == 0).all())

    def test_remove_yaw(self):
        r = np.array([[0., -1, 0], [1, 0, 0], [0, 0, 1]])
        tilt = np.array([[1., 0, 0], [0, .8, -.6], [0, .6, .8]])
        pose = np.eye(4)
        pose[:3, :3] = r @ tilt
        np.testing.assert_allclose(level_rotation(pose), tilt, atol=1e-12)
