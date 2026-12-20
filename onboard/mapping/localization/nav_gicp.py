"""Onboard FFT hypotheses, refined against a cached 3D small_gicp map."""
import sys
from math import atan2, cos, sin
from pathlib import Path

import numpy as np

from lio_registration import Locator, _rotation


def load_gicp():
    # Keep the ABI-specific wheel out of the shared ROS Python environment.
    packages = Path(__file__).resolve().parents[1] / 'packages' / 'small-gicp-1.0.1' / 'lib'
    sys.path.insert(0, str(packages))
    try:
        import small_gicp
        return small_gicp
    finally:
        sys.path.pop(0)


class GlobalLocator(Locator):
    def __init__(self, map_xyz, *, min_z):
        super().__init__(map_xyz, min_z=min_z)
        self.gicp = load_gicp()
        self.target, self.tree = self.gicp.preprocess_points(self.obstacles(map_xyz))
        self.source = None

    def obstacles(self, xyz):
        return xyz[np.isfinite(xyz).all(axis=1) & (xyz[:, 2] > self.min_z)]

    def locate(self, scan_xyz, prior=None, *, dense=False):
        # Keep the existing high-rate planar tracker. Only global searches
        # need a covariance cloud, shared across all FFT hypotheses.
        if prior is not None:
            return super().locate(scan_xyz, prior, dense=dense)
        points = self.obstacles(scan_xyz)
        if len(points) < 3:
            return None
        self.source, _ = self.gicp.preprocess_points(points)
        try:
            return super().locate(scan_xyz, dense=dense)
        finally:
            self.source = None

    def _align(self, scan, seed):
        if self.source is None:
            return super()._align(scan, seed)
        x, y, yaw = seed
        c, s = cos(yaw), sin(yaw)
        initial = np.array([[c, -s, 0., x], [s, c, 0., y],
                            [0., 0., 1., 0.], [0., 0., 0., 1.]])
        result = self.gicp.align(self.target, self.source, self.tree,
                                 init_T_target_source=initial, registration_type='GICP')
        if not result.converged or not result.num_inliers:
            return None
        transform = result.T_target_source
        if not np.isfinite(transform).all():
            return None
        # Nav2 consumes map->odom in the gravity-aligned plane. Rank the
        # transform actually published, using the original Locator score.
        x, y = map(float, transform[:2, 3])
        yaw = atan2(transform[1, 0], transform[0, 0])
        query = scan.copy()
        query[:, :2] = scan[:, :2] @ _rotation(yaw) + (x, y)
        _, d2 = self._nearest(query)
        return float(np.maximum(0, 1-d2/.16**2).mean()), (x, y, yaw)
