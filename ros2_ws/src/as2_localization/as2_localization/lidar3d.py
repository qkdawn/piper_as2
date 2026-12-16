"""Rolling, time-ordered LiDAR and IMU for the upright, planar Arena."""
import mujoco as mj
import numpy as np

from .arena_scene import STEP
from .as2 import HEIGHT

POINT = np.dtype([(name, '<f4') for name in ('x', 'y', 'z', 'intensity')]
                 + [('ring', '<u2'), ('timestamp', '<f8')])
MAX_RANGE = 15.


class Lidar3D:
    def __init__(self, model, period, columns=360, rings=128):
        self.steps = round(period / STEP)
        if (not isinstance(columns, int) or columns <= 0 or columns % self.steps
                or not isinstance(rings, int) or not 2 <= rings <= 128):
            raise ValueError(f"expected multiples of {self.steps} columns and 2..128 rings")
        self.base = model.body('base').id
        self.crate = model.body_geomadr[model.body('crate').id]
        self.batch = columns // self.steps
        az = np.arange(columns) * (2*np.pi / columns) - np.pi
        self.axes = np.column_stack((np.cos(az), np.sin(az), np.zeros(columns)))
        el = np.deg2rad(np.linspace(-25., 15., rings))
        self.cos = np.cos(el)
        self.sin = np.sin(el)
        self.tan = np.tan(el)
        self.floor = np.full(rings, np.inf)
        np.divide(-HEIGHT/2, self.sin, out=self.floor, where=self.sin < 0)
        self.dist = np.empty(columns)
        self.hits = np.empty(columns, dtype=np.int32)
        self.overflow = []
        self.imu = np.empty((self.steps + 1, 7))
        self.points = np.empty((columns, rings), dtype=POINT)
        self.points['intensity'] = 1.
        self.points['ring'] = np.arange(rings)
        self.scan = np.empty(0, dtype=POINT)

    def sample(self, model, data, i):
        """Call just after mj_step. Sensor and geom transforms still refer to t_i."""
        if i == 0:
            self.overflow.clear()
        self.imu[i, 1:] = data.sensordata[3:9]
        start = i*self.batch
        rows = slice(start, start+self.batch)
        origin = data.xpos[self.base]
        rays = self.axes[rows] @ data.xmat[self.base].reshape(3, 3).T
        hits, dist = self.hits[rows], self.dist[rows]
        mj.mj_multiRay(model, data, origin, rays.ravel(), None, True, self.base,
                       hits, dist, None, self.batch, MAX_RANGE)
        # All walls have equal height. A beam clearing the shorter crate
        # can still see a wall behind it, so trace those beams individually.
        if self.crate in hits:
            top = data.geom_xpos[self.crate, 2] + model.geom_size[self.crate, 2]
            j, k = np.nonzero((hits[:, None] == self.crate) &
                              (origin[2] + dist[:, None]*self.tan > top))
            if len(j):
                directions = rays[j] * self.cos[k, None]
                directions[:, 2] = self.sin[k]
                depth = np.empty(len(j))
                mj.mj_multiRay(model, data, origin, directions.ravel(), None, True,
                               self.base, np.empty(len(j), np.int32), depth, None,
                               len(j), MAX_RANGE)
                self.overflow.append((start+j, k, depth))

    def finish(self, model, data):
        """After mj_forward, close the IMU interval and emit only local hits."""
        self.imu[-1, 1:] = data.sensordata[3:9]
        self.imu[:, 0] = np.round(data.time + (np.arange(self.steps+1)-self.steps)*STEP, 9)
        self.points['timestamp'] = np.repeat(self.imu[:-1, 0], self.batch)[:, None]
        top = data.geom_xpos[self.hits, 2] + model.geom_size[self.hits, 2]
        z = HEIGHT/2 + self.dist[:, None]*self.tan
        wall = (self.hits[:, None] >= 0) & (z >= 0) & (z <= top[:, None])
        depth = np.where(wall, self.dist[:, None]/self.cos, np.inf)
        for j, k, ranges in self.overflow:
            depth[j, k] = ranges
        np.minimum(depth, self.floor, out=depth)
        valid = (depth >= .08) & (depth <= MAX_RANGE)
        depth[~valid] = 0.
        planar = depth*self.cos
        self.points['x'] = planar*self.axes[:, :1]
        self.points['y'] = planar*self.axes[:, 1:2]
        self.points['z'] = depth*self.sin
        self.scan = self.points[valid]
