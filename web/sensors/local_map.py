"""Short-range 3-D registration of IMU-covered scans. No ROS graph or live input."""
import hashlib

import numpy as np
from scipy.spatial import cKDTree


def ply_header(count):
    return (("ply\nformat binary_little_endian 1.0\nelement vertex %d\n"
             "property float x\nproperty float y\nproperty float z\nend_header\n") % count).encode("ascii")


def encode_map(points):
    return ply_header(len(points)) + np.asarray(points, dtype="<f4").tobytes()


def read_reference_map(folder, meta):
    """Only accept the binary XYZ layout produced by the offline mapping scripts."""
    raw = (folder / "map.ply").read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta["map_sha256"]:
        raise ValueError("reference map checksum mismatch")
    count = meta["map_points"]
    header = ply_header(count)
    if not raw.startswith(header) or len(raw) != len(header) + 12 * count:
        raise ValueError("invalid binary XYZ map")
    return np.frombuffer(raw, dtype="<f4", offset=len(header)).reshape(-1, 3)


def voxel(points, size=.04):
    p = np.asarray(points, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] != 3 or not np.isfinite(p).all():
        raise ValueError("invalid XYZ data")
    _, ids, counts = np.unique(np.floor(p / size), axis=0, return_inverse=True, return_counts=True)
    return np.column_stack([np.bincount(ids, weights=x) / counts for x in p.T])


def transform(points, pose):
    return points @ pose[:3, :3].T + pose[:3, 3]


def icp(points, tree, seed, stages, *, overlap, distinct, tolerance, failure):
    """Trim outliers before fitting a rigid transform. Reflections are never valid poses."""
    pose = seed.copy()
    for radius, rounds in stages:
        for _ in range(rounds):
            p = transform(points, pose)
            distances, indices = tree.query(p, distance_upper_bound=radius)
            good = np.isfinite(distances)
            if good.mean() < overlap or len(np.unique(indices[good])) < distinct * len(points):
                raise ValueError(failure)
            mask = good & (distances <= np.quantile(distances[good], .9))
            a, b = p[mask], tree.data[indices[mask]]
            ca, cb = a.mean(0), b.mean(0)
            u, _, vt = np.linalg.svd((a-ca).T @ (b-cb))
            if np.linalg.det(vt.T @ u.T) < 0:
                vt[-1] *= -1
            step = np.eye(4)
            step[:3, :3] = vt.T @ u.T
            step[:3, 3] = cb - step[:3, :3] @ ca
            pose = step @ pose
            converged = np.linalg.norm(step - np.eye(4)) < tolerance
            if converged:
                break
    return pose, float(np.sqrt(np.mean(distances[good]**2))), float(good.mean()), converged


def register(points, tree, seed, *, iterations=45):
    if len(points) < 100 or np.linalg.matrix_rank(points-points.mean(0)) < 3:
        raise ValueError("insufficient 3D geometry")
    if iterations <= 0:
        raise ValueError("registration did not converge")
    pose, rmse, overlap, converged = icp(points, tree, seed, [(.12, iterations)],
        overlap=.7, distinct=.35, tolerance=1e-4, failure="insufficient map overlap")
    if not converged:
        raise ValueError("registration did not converge")
    if rmse > .045:
        raise ValueError("high registration residual")
    return pose, rmse, overlap


def build(scans, train, reference=None):
    if reference is None and train < 2:
        raise ValueError("need multiple map scans")
    if reference is not None:
        if train != 0:
            raise ValueError("cannot update a frozen map")
        model = reference
        tree = cKDTree(model)
    pose = np.eye(4)
    frames, trajectory = [], []
    for i, (stamp, points) in enumerate(scans):
        if i or reference is not None:
            pose, residual, overlap = register(points, tree, pose)
        else:
            residual, overlap = None, None
        if i < train:
            frames.append(transform(points, pose))
            model = voxel(np.vstack(frames))
            tree = cKDTree(model)
        trajectory.append(dict(stamp_ns=stamp, stage="map" if i < train else "localize",
                               map_T_sensor=pose.tolist(), rmse_m=residual, overlap=overlap))
    if len(trajectory) <= train:
        raise ValueError("need held-out scans for localization")
    return model, trajectory
