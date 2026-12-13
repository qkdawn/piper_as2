"""Short-range 3-D registration of IMU-covered scans. No ROS graph or live input."""
import numpy as np
from scipy.spatial import cKDTree


def voxel(points, size=.04):
    p = np.asarray(points, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] != 3 or not np.isfinite(p).all():
        raise ValueError("invalid XYZ data")
    _, ids, counts = np.unique(np.floor(p / size), axis=0, return_inverse=True, return_counts=True)
    return np.column_stack([np.bincount(ids, weights=x) / counts for x in p.T])


def transform(points, pose):
    return points @ pose[:3, :3].T + pose[:3, 3]


def register(points, tree, seed, *, iterations=45):
    """Local ICP with a bounded correspondence radius and trimmed residuals."""
    pose = seed.copy()
    if len(points) < 100 or np.linalg.matrix_rank(points-points.mean(0)) < 3:
        raise ValueError("insufficient 3D geometry")
    for _ in range(iterations):
        p = transform(points, pose)
        distances, indices = tree.query(p, distance_upper_bound=.12)
        good = np.isfinite(distances)
        if good.mean() < .7 or len(np.unique(indices[good])) < .35 * len(points):
            raise ValueError("insufficient map overlap")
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
        if np.linalg.norm(step - np.eye(4)) < 1e-4:
            rmse = float(np.sqrt(np.mean(distances[good]**2)))
            if rmse > .045:
                raise ValueError("high registration residual")
            return pose, rmse, float(good.mean())
    raise ValueError("registration did not converge")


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
