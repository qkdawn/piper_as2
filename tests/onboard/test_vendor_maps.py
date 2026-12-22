"""No ROS, network or motion. Check byte order and failure modes."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import ctypes
import numpy as np
from onboard.perception.lidar.nav_vendor_maps import collision_layers, height_surface, voxel_layers


class VendorMapTests(unittest.TestCase):
    def test_height_unknown_does_not_become_ground(self):
        h = NS(frame_id='body', width=128, height=128, resolution=.05,
               origin=[-3.2, -3.2], data=np.full(128*128, 1e9))
        h.data[128] = -.35
        z = height_surface(h)
        self.assertAlmostEqual(z[1, 0], -.35)
        self.assertEqual(np.isfinite(z).sum(), 1)
        self.assertEqual(h.data[0], 1e9)

    def test_signed_bytes_and_asymmetric_axes(self):
        origin = NS(position=NS(x=-3.2, y=-3.2, z=0), orientation=NS(x=0, y=0, z=0, w=1))
        g = NS(header=NS(frame_id='body_voxel_rgb24_v1'),
               info=NS(width=128, height=128, origin=origin, resolution=.05),
               data=np.zeros(128*128*3, dtype=np.int8))
        g.data[3:6] = [-128, 2, 1]
        layers = collision_layers(g)
        self.assertEqual(np.flatnonzero(layers[:, 0, 1]).tolist(), [0, 9, 23])
        g.header.frame_id = 'map'
        with self.assertRaises(ValueError):
            collision_layers(g)

    def test_voxel_order_and_short_block(self):
        v = NS(width=[128, 128, 38], resolution=.05, frame_id='odom',
               origin=[0, 0, 0], src_size=77824, data=b'x')
        def fake_decode(src, out, length, size):
            ctypes.memmove(out, bytes(2048)+b'\x40', 2049)
            return size
        with patch('ctypes.CDLL') as lib:
            decoder = lib.return_value.LZ4_decompress_safe
            decoder.side_effect = fake_decode
            self.assertEqual(np.argwhere(voxel_layers(v)).tolist(), [[1, 0, 1]])
            decoder.side_effect = None
            decoder.return_value = -1
            with self.assertRaises(ValueError):
                voxel_layers(v)
            v.src_size += 1
            with self.assertRaises(ValueError):
                voxel_layers(v)
            self.assertEqual(decoder.call_count, 2)
