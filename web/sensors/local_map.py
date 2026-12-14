"""Short-range 3-D registration of IMU-covered scans. No ROS graph or live input."""
import hashlib
import os
from functools import lru_cache
from pathlib import Path

import numpy as np


def ply_header(count):
    return (("ply\nformat binary_little_endian 1.0\nelement vertex %d\n"
             "property float x\nproperty float y\nproperty float z\nend_header\n") % count).encode("ascii")


def encode_map(points):
    return ply_header(len(points)) + np.asarray(points, dtype="<f4").tobytes()


def read_reference_map(folder, meta=None):
    """Only accept the binary XYZ layout produced by the offline mapping scripts."""
    raw = (folder / "map.ply").read_bytes()
    if meta is not None and hashlib.sha256(raw).hexdigest() != meta["map_sha256"]:
        raise ValueError("reference map checksum mismatch")
    start = raw.find(b"end_header\n") + len(b"end_header\n")
    count, extra = divmod(len(raw) - start, 12)
    expected = meta["map_points"] if meta is not None else count
    if extra or not count or count != expected or raw[:start] != ply_header(count):
        raise ValueError("invalid binary XYZ map")
    return np.frombuffer(raw, dtype="<f4", offset=start).reshape(-1, 3)


@lru_cache(maxsize=1)
def pcl():
    try:
        if os.name == "nt":
            with os.add_dll_directory(str(Path(__file__).resolve().parents[2] / ".cache/pcl/Library/bin")):
                import _as2pcl
        else:
            import _as2pcl
    except (ImportError, OSError) as exc:
        raise ValueError("离线配准需要 PCL，请运行 python script/setup-pcl.py") from exc
    return _as2pcl


def voxel(points, size=.04):
    # Center the first voxel on the cloud minimum to preserve the existing map density.
    origin = np.min(points, axis=0) - size / 2
    return pcl().voxel(points - origin, size) + origin


def transform(points, pose):
    return points @ pose[:3, :3].T + pose[:3, 3]


def icp(points, target, seed, stages, *, overlap, distinct, tolerance, failure):
    pose = seed
    for radius, rounds in stages:
        pose, converged, count, unique, rmse = pcl().align(points, target, pose, radius, rounds, tolerance)
        if count < overlap * len(points) or unique < distinct * len(points):
            raise ValueError(failure)
    return pose.astype(float), rmse, count / len(points), converged


def register(points, target, seed, *, iterations=45):
    if len(points) < 100 or np.linalg.matrix_rank(points-points.mean(0)) < 3:
        raise ValueError("insufficient 3D geometry")
    if iterations <= 0:
        raise ValueError("registration did not converge")
    pose, rmse, overlap, converged = icp(points, target, seed, [(.12, iterations)],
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
    pose = np.eye(4)
    frames, trajectory = [], []
    for i, (stamp, points) in enumerate(scans):
        if i or reference is not None:
            pose, residual, overlap = register(points, model, pose)
        else:
            residual, overlap = None, None
        if i < train:
            frames.append(transform(points, pose))
            model = voxel(np.vstack(frames))
        trajectory.append(dict(stamp_ns=stamp, stage="map" if i < train else "localize",
                               map_T_sensor=pose.tolist(), rmse_m=residual, overlap=overlap))
    if len(trajectory) <= train:
        raise ValueError("need held-out scans for localization")
    return model, trajectory
