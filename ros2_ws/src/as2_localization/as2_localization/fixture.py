"""Room surfaces for a synthetic scanner. Only the measurement generator sees true poses."""
import math
import numpy as np
from .geometry import planar, project, Odometry
from .registration import fixture, estimate

DEFAULT = dict(height=(.1, 1.2), distance=(.08, 15.), self_box=(-.3, -.2, .3, .2), bins=360)
ROOM = [(-4., -3., 4., 3.), (1.1, -.6, 1.6, 1.6), (-2.4, .9, -.8, 1.3)]


def cloud(pose):
    """Return visible hits in the sensor frame, one beam per degree."""
    x, y = pose[:2, 3]
    a = np.arange(360)*math.pi/180 + math.atan2(pose[1, 0], pose[0, 0])
    rays = np.stack((np.cos(a), np.sin(a)))
    ranges = np.full(360, np.inf)
    for left, bottom, right, top in ROOM:
        for i, origin, other, lo, hi, edges in (
                (0, x, y, bottom, top, (left, right)), (1, y, x, left, right, (bottom, top))):
            for edge in edges:
                dist = np.divide(edge-origin, rays[i], out=np.full(360, -1.), where=np.abs(rays[i])>1e-9)
                coord = other + dist*rays[1-i]
                valid = (dist > 0) & (coord >= lo-1e-8) & (coord <= hi+1e-8)
                ranges[valid] = np.minimum(ranges[valid], dist[valid])
    local = (pose[:2, :2].T @ rays * ranges).T
    return np.column_stack((local, np.zeros(len(local))))


def trajectory():
    scans, reference = fixture()
    # Use a second data stream (independent noisy, shuffled landmark scans) for odometry.
    poses = estimate(scans)
    return poses, [cloud(p) for p in reference]


def series(offset=(0., 0.), *, bins=360):
    poses, clouds = trajectory()
    if tuple(offset) != (0., 0.):
        base = planar(*offset, 0.)
        _, reference = fixture()
        clouds = [cloud(base @ p) for p in reference]
    odom = Odometry(np.eye(4))
    mount = np.eye(4)
    mount[2, 3] = .4  # synthetic scanner only
    for i, (pose, xyz) in enumerate(zip(poses, clouds)):
        flat, body, velocity = odom.observe(10**9+i*100_000_000, pose)
        scan = project(xyz, body @ mount, **dict(DEFAULT, bins=bins))
        yield flat, velocity, scan


def validate(mode, publishers):
    if mode not in ("mapping", "localization"):
        raise ValueError("select mapping or localization")
    expected = {"map->odom": "slam_toolbox" if mode == "mapping" else "amcl",
                "odom->base_footprint": "offline_adapter"}
    if len(publishers) != len(expected) or dict(publishers) != expected:
        raise ValueError("missing or competing transform owner")
    return expected
