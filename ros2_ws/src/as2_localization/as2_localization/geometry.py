"""Right-handed transforms. T_parent_child maps child coordinates into parent."""
from math import atan2, cos, sin, pi
import numpy as np


def vector(value, size):
    v = np.asarray(value, dtype=float)
    if v.shape != (size,) or not np.isfinite(v).all():
        raise ValueError(f"expected {size} finite numbers")
    return v


def transform(xyz, xyzw):
    x, y, z, w = q = vector(xyzw, 4)
    if abs(q @ q - 1) > 1e-4:
        raise ValueError("quaternion not normalized")
    x, y, z, w = q / np.linalg.norm(q)
    m = np.eye(4)
    m[:3, :3] = [
        [1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)],
        [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
        [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]]
    m[:3, 3] = vector(xyz, 3)
    return m


def planar(x, y, yaw):
    return transform((x, y, 0), (0, 0, sin(yaw/2), cos(yaw/2)))


def rigid(m):
    m = np.asarray(m, dtype=float)
    if (m.shape != (4, 4) or not np.isfinite(m).all()
            or not np.allclose(m[3], [0, 0, 0, 1])
            or not np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3))
            or not np.isclose(np.linalg.det(m[:3, :3]), 1)):
        raise ValueError("invalid rigid transform")
    return m


def footprint(odom_base):
    m = rigid(odom_base)
    if np.hypot(m[1, 0], m[0, 0]) < 1e-6:
        raise ValueError("unobservable yaw")
    yaw = atan2(m[1, 0], m[0, 0])
    flat = planar(m[0, 3], m[1, 3], yaw)
    return flat, np.linalg.inv(flat) @ m


def body_twist(odom_sensor, sensor_base, linear_world, angular_world):
    """Shift world velocity from sensor origin to base origin then rotate into base."""
    pose = rigid(odom_sensor) @ rigid(sensor_base)
    omega = vector(angular_world, 3)
    arm = pose[:3, 3] - odom_sensor[:3, 3]
    world = vector(linear_world, 3) + np.cross(omega, arm)
    return pose[:3, :3].T @ world, pose[:3, :3].T @ omega


class Odometry:
    """Estimate planar twist from successive corrected poses, never substitute zero."""
    def __init__(self, sensor_base, max_dt=.25):
        self.mount = rigid(sensor_base).copy()
        if not 0 < max_dt <= 1:
            raise ValueError("invalid max_dt")
        self.max_dt = max_dt
        self.previous = None

    def observe(self, stamp_ns, odom_sensor):
        if not isinstance(stamp_ns, int) or stamp_ns <= 0:
            raise ValueError("invalid device time")
        flat, body = footprint(rigid(odom_sensor) @ self.mount)
        twist = None
        if self.previous:
            stamp, pose = self.previous
            dt = (stamp_ns-stamp) / 1e9
            if dt <= 0:
                raise ValueError("old device time")
            if dt <= self.max_dt:
                delta = np.linalg.inv(flat) @ pose
                twist = -np.array([delta[0, 3], delta[1, 3], atan2(delta[1, 0], delta[0, 0])]) / dt
        self.previous = stamp_ns, flat
        return flat, body, twist


def project(xyz, footprint_lidar, *, height, distance, self_box, bins=720):
    """Nearest obstacle per angular bin after tilt and translation compensation."""
    low, high = vector(height, 2)
    near, far = vector(distance, 2)
    xmin, ymin, xmax, ymax = vector(self_box, 4)
    if not (low < high and 0 < near < far and xmin < xmax and ymin < ymax
            and type(bins) is int and 4 <= bins <= 8192):
        raise ValueError("invalid scan settings")
    m = rigid(footprint_lidar)
    xyz = np.asarray(xyz, dtype=float)
    if xyz.ndim != 2 or xyz.shape[1] != 3:
        raise ValueError("expected Nx3 cloud")
    xyz = xyz[np.isfinite(xyz).all(axis=1)]
    x, y, z = (xyz @ m[:3, :3].T + m[:3, 3]).T
    r = np.hypot(x, y)
    own = (x >= xmin) & (x <= xmax) & (y >= ymin) & (y <= ymax)
    valid = ~own & (z >= low) & (z <= high) & (r >= near) & (r <= far)
    inc = 2*pi / bins
    indices = np.rint((np.arctan2(y[valid], x[valid]) + pi)/inc).astype(int) % bins
    ranges = np.full(bins, np.inf, dtype=np.float32)
    np.minimum.at(ranges, indices, r[valid])
    return dict(angle_min=-pi, angle_max=pi-inc, angle_increment=inc,
                range_min=near, range_max=far, ranges=ranges)
