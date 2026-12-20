"""AS2 URDF collision containment in the deskewed JT128 frame. No shadow removal."""
from collections import deque
import ctypes
import json
from itertools import islice
import math
import socket
import struct
import subprocess
import xml.etree.ElementTree as ET

import numpy as np


MOTORS = tuple(f'{leg}_{part}_joint' for leg in ('FR', 'FL', 'RR', 'RL')
               for part in ('hip', 'thigh', 'calf'))


def rotation(rpy):
    cr, cp, cy = map(math.cos, rpy)
    sr, sp, sy = map(math.sin, rpy)
    return np.array([[cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
                     [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr], [-sp, cp*sr, cp*cr]])


def vector(element, key):
    return np.array([float(v) for v in element.attrib[key].split()])


def origin(element):
    pose = element.find('origin')
    matrix = np.eye(4)
    matrix[:3, :3] = rotation(vector(pose, 'rpy'))
    matrix[:3, 3] = vector(pose, 'xyz')
    return matrix


class Model:
    def __init__(self, path, mount):
        self.mount = mount
        robot = ET.parse(path)
        self.chain = []
        self.limits = np.zeros((12, 2))
        for joint in robot.findall('joint'):
            if joint.get('type') == 'floating':
                continue
            index = axis = None
            if joint.get('type') != 'fixed':
                index = MOTORS.index(joint.get('name'))
                axis = vector(joint.find('axis'), 'xyz')
                if not (np.array_equal(axis, [1, 0, 0]) or np.array_equal(axis, [0, 1, 0])):
                    raise ValueError('Unexpected AS2 joint axis')
                limit = joint.find('limit')
                self.limits[index] = float(limit.get('lower')), float(limit.get('upper'))
            self.chain.append((joint.find('parent').get('link'), joint.find('child').get('link'),
                               origin(joint), index, axis))
        self.shapes = []
        for link in robot.findall('link'):
            for collision in link.findall('collision'):
                shape = collision.find('geometry')[0]
                kind = shape.tag
                if kind == 'box':
                    size = vector(shape, 'size') / 2
                elif kind == 'sphere':
                    size = float(shape.get('radius'))
                elif kind == 'cylinder':
                    size = float(shape.get('radius')), float(shape.get('length')) / 2
                else:
                    raise ValueError('Unsupported AS2 collision geometry')
                self.shapes.append((link.get('name'), origin(collision), kind, size))
        if len(self.shapes) != 31 or np.any(self.limits[:, 0] >= self.limits[:, 1]):
            raise ValueError('Incomplete AS2 collision model')

    def load_echo_geometry(self, path):
        """Measured return bounds already include scatter. Never pad them again."""
        boxes = json.loads(path.read_bytes())
        links = {name for name, *_ in self.shapes}
        for box in boxes:
            link = box['link']
            bounds = np.asarray(box['bounds_mm'], dtype=float) / 1000
            if (link not in links or bounds.shape != (2, 3) or not np.isfinite(bounds).all()
                    or not (bounds[0] < bounds[1]).all()):
                raise ValueError('Invalid link-local echo geometry')
            offset = np.eye(4)
            offset[:3, 3] = bounds.mean(axis=0)
            self.shapes.append((link, offset, 'echo_box', (bounds[1] - bounds[0])/2))

    @staticmethod
    def padding(name, kind):
        return 0. if name == 'base_link' or kind == 'echo_box' else .01

    def poses(self, q):
        frames = {'base_link': np.eye(4)}
        for parent, child, offset, index, axis in self.chain:
            pose = frames[parent] @ offset
            if index is not None:
                pose[:3, :3] = pose[:3, :3] @ rotation(axis * q[index])
            frames[child] = pose
        return frames

    def load_native(self, library):
        fn = ctypes.CDLL(str(library)).as2_contains
        matrix = np.ctypeslib.ndpointer(np.float64, ndim=2, flags='C_CONTIGUOUS')
        fn.argtypes = [matrix, ctypes.c_size_t, matrix, ctypes.c_size_t,
                       np.ctypeslib.ndpointer(np.uint8, ndim=1, flags='C_CONTIGUOUS')]
        fn.restype = ctypes.c_int
        self.native = fn

    def native_mask(self, points, frames):
        rows = np.zeros((len(self.shapes), 17))
        for row, (name, offset, kind, size) in zip(rows, self.shapes):
            if kind == 'sphere':
                row[:2] = 1, size
            elif kind == 'cylinder':
                row[:3] = 2, size[0], 2*size[1]
            else:
                row[0], row[1:4] = 3, 2*size
            row[4] = self.padding(name, kind)
            row[5:] = (frames[name] @ offset)[:3].ravel()
        result = np.zeros(len(points), dtype=np.uint8)
        if self.native(np.ascontiguousarray(points, dtype=np.float64), len(points), rows, len(rows), result):
            raise ValueError('Invalid robot_self_filter shape')
        return result.view(bool)

    def filter(self, cloud, q, counts=None):
        frames = self.poses(q)
        # Broad phase only. The URDF is rigidly attached to the sensor, not the floor.
        ix = np.flatnonzero(np.einsum('ij,ij->i', cloud, cloud) < 1.2**2)
        points = cloud[ix] @ self.mount[:3, :3].T + self.mount[:3, 3]
        if counts is None and hasattr(self, 'native'):
            own = self.native_mask(points, frames)
        else:
            own = self.reference_mask(points, frames, counts)
        keep = np.ones(len(cloud), dtype=bool)
        keep[ix[own]] = False
        return cloud[keep]

    def reference_mask(self, points, frames, counts):
        own = np.zeros(len(points), dtype=bool)
        for name, offset, kind, size in self.shapes:
            transform = frames[name] @ offset
            local = (points - transform[:3, 3]) @ transform[:3, :3]
            # No expansion of the head or torso into the sensor aperture.
            pad = self.padding(name, kind)
            before = own.sum() if counts is not None else 0
            if kind in ('box', 'echo_box'):
                own |= (np.abs(local) <= size + pad).all(axis=1)
            elif kind == 'sphere':
                own |= np.einsum('ij,ij->i', local, local) <= (size + pad)**2
            else:
                x, y, z = local.T
                own |= (x*x + y*y <= (size[0] + pad)**2) & (np.abs(z) <= size[1] + pad)
            if counts is not None and own.sum() > before:
                counts[name] = counts.get(name, 0) + int(own.sum()-before)
        return own


def interpolate(samples, stamp):
    # Compare in one domain: factory source time or legacy local time.
    for (right, b), (left, a) in zip(reversed(samples), islice(reversed(samples), 1, None)):
        if left <= stamp <= right and 0 < right - left <= 80_000_000:
            return a + (b-a)*((stamp-left)/(right-left)), (right-left)/1e6
    return None, None


class JointHistory:
    def __init__(self, model):
        self.model = model
        self.samples = deque(maxlen=32)

    def add(self, ns, values):
        q = np.asarray(values)
        low, high = self.model.limits.T
        if q.shape != low.shape or not ((low <= q) & (q <= high)).all():
            self.samples.clear()
            return
        if self.samples and ns <= self.samples[-1][0]:
            self.samples.clear()
        self.samples.append((ns, q))

    def filter(self, points, stamp, counts=None):
        q, span = interpolate(self.samples, stamp)
        if q is None:
            return points, dict(active=False, removed=0, reason='no_bracket')
        result = self.model.filter(points, q, counts)
        return result, dict(active=True, span_ms=round(span, 2), removed=len(points)-len(result))


class JointFilter(JointHistory):
    def __init__(self, directory, mount, *, factory=False):
        super().__init__(Model(directory / 'as2.urdf', mount))
        geometry = directory / 'factory_echoes.json'
        if factory and geometry.exists():
            self.model.load_echo_geometry(geometry)
        # Full-rate LowState needs more than 32 samples during deskew and CMU.
        self.samples = deque(maxlen=1024)
        if (directory / 'libas2_contains.so').exists():
            self.model.load_native(directory / 'libas2_contains.so')
        self.sock, peer = socket.socketpair(type=socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        with peer:
            self.reader = subprocess.Popen(['/bin/bash', str(directory / 'navigation_frontend.sh'),
                                            'joints', str(peer.fileno())], pass_fds=(peer.fileno(),))

    def drain(self):
        while True:
            try:
                raw = self.sock.recv(128)
            except BlockingIOError:
                break
            ns, *values = struct.unpack('<Q12f', raw)
            self.add(ns, values)

    def filter(self, points, stamp):
        self.drain()
        if self.reader.poll() is not None:
            return points, dict(active=False, removed=0, reason='reader_exited')
        return super().filter(points, stamp)

    def close(self):
        self.sock.close()
        if self.reader.poll() is None:
            self.reader.terminate()
            self.reader.wait(timeout=3)


if __name__ == '__main__':
    from pathlib import Path
    from nav_sensors import rigid
    root = Path(__file__).resolve().parent
    mount = rigid(json.loads((root/'base_link_from_jt128.json').read_bytes()))
    model = Model(root/'as2.urdf', mount)
    if (root/'factory_echoes.json').exists():
        model.load_echo_geometry(root/'factory_echoes.json')
    model.filter(np.zeros((1, 3)), model.limits.mean(axis=1))
