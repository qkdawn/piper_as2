"""AS2 factory map inspection only. Return measured surfaces/bits, never free space.

Arrays use [y,x] and [z,y,x], lowest layer first. No map-to-Nav2 policy.
The collision grid's vertical origin is an empirical hypothesis, not in its header.
"""
import ctypes
import math

import numpy as np


def _geometry(frame, expected, width, height, resolution, origin):
    if (frame != expected or (width, height) != (128, 128)
            or not math.isclose(resolution, .05, abs_tol=1e-6)
            or not np.allclose(origin, [-3.2, -3.2], atol=1e-6, rtol=0)):
        raise ValueError('Unexpected AS2 factory map geometry')


def height_surface(msg):
    """Sensor-relative heights. The 1e9 sentinel is finite and must be masked."""
    _geometry(msg.frame_id, 'body', msg.width, msg.height, msg.resolution, msg.origin)
    values = np.array(msg.data, dtype=np.float32, copy=True).reshape(128, 128)
    values[(values == 1e9) | ~np.isfinite(values)] = np.nan
    return values


def collision_layers(msg):
    """The three signed ROS bytes per XY cell contain 24 bits, not a probability."""
    g = msg.info
    p, q = g.origin.position, g.origin.orientation
    _geometry(msg.header.frame_id, 'body_voxel_rgb24_v1', g.width, g.height,
              g.resolution, [p.x, p.y])
    if not np.allclose([p.z, q.x, q.y, q.z, q.w], [0, 0, 0, 0, 1]):
        raise ValueError('Unexpected collision grid transform')
    cells = np.asarray(msg.data, dtype=np.int8).view(np.uint8).reshape(128, 128, 3)
    return np.unpackbits(cells, axis=2, bitorder='big')[:, :, ::-1].transpose(2, 0, 1)


def voxel_layers(msg):
    """Bounded LZ4 block decode for the observed JT128 odom voxel format."""
    size = 128 * 128 * 38 // 8
    if (msg.frame_id != 'odom' or tuple(msg.width) != (128, 128, 38)
            or msg.src_size != size or not math.isclose(msg.resolution, .05, abs_tol=1e-6)
            or len(msg.origin) != 3 or not np.isfinite(msg.origin).all()
            or not 0 < len(msg.data) <= size + size // 255 + 16):
        raise ValueError('Unexpected AS2 voxel metadata')
    raw = ctypes.create_string_buffer(size)
    decode = ctypes.CDLL('liblz4.so.1').LZ4_decompress_safe
    decode.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int)
    decode.restype = ctypes.c_int
    payload = bytes(msg.data)
    if decode(payload, raw, len(payload), size) != size:
        raise ValueError('Invalid AS2 voxel block')
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8), bitorder='big')
    return bits.reshape(38, 128, 128)
