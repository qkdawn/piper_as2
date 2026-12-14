"""Short-range 3-D registration of IMU-covered scans. No ROS graph or live input."""
from file_digest import sha256
import os
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np


def encode_cloud(fields, fmt):
    """Write the original scalar types, without PointCloud2 padding or preview sampling."""
    from io import BytesIO
    names = tuple(fields)
    arrays = [v.ravel() for v in fields.values()]
    types = [a.dtype.newbyteorder("<") for a in arrays]
    out = BytesIO()
    if fmt == "ply":
        from plyfile import PlyData, PlyElement
        vertices = np.rec.fromarrays(arrays, dtype=list(zip(names, types)))
        PlyData([PlyElement.describe(vertices, "vertex")], byte_order="<").write(out)
    elif fmt == "pcd":
        from pypcd4 import PointCloud
        PointCloud.from_points(arrays, names, types).save(out)
    else:
        raise ValueError("不支持的点云格式")
    return out.getvalue()


def encode_map(points):
    return encode_cloud(dict(zip("xyz", np.asarray(points, dtype="<f4").T)), "ply")


def cloud_file(folder):
    paths = [p for p in folder.iterdir() if p.suffix.lower() in (".ply", ".pcd")]
    if len(paths) > 1 or any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("请选择一份本地点云")
    return paths[0] if paths else None


def read_cloud(path):
    if path is None:
        raise ValueError("地图没有点云")
    from plyfile import PlyData, PlyParseError
    try:
        if path.suffix.lower() == ".pcd":
            from pypcd4 import PointCloud
            data = PointCloud.from_path(path)
            xyz = data.numpy(["x", "y", "z"])
            if len(xyz) != data.points:
                raise ValueError("点数不符")
        else:
            vertices = PlyData.read(str(path))["vertex"]
            xyz = np.column_stack([vertices[k] for k in "xyz"])
        points = np.asarray(xyz, dtype="<f4").reshape(-1, 3)
        points = points[np.isfinite(points).all(axis=1)]
    except (ValueError, KeyError, TypeError, IndexError, EOFError, RuntimeError, PlyParseError) as exc:
        raise ValueError("无法解析点云 XYZ 坐标") from exc
    if not len(points):
        raise ValueError("点云缺少有效的 XYZ 坐标")
    return points


def read_reference_map(folder, meta=None):
    path = cloud_file(folder)
    if path and meta is not None:
        with path.open("rb") as stream:
            if sha256(stream) != meta["map_sha256"]:
                raise ValueError("reference map checksum mismatch")
    points = read_cloud(path)
    if meta is not None and len(points) != meta["map_points"]:
        raise ValueError("reference map point count mismatch")
    return points


@lru_cache(maxsize=1)
def pcl():
    root = Path(__file__).resolve().parents[2] / ".cache/pcl"
    try:
        from sysconfig import get_config_var
        path = root / "python" / ("_as2pcl" + get_config_var("EXT_SUFFIX"))
        spec = spec_from_file_location("_as2pcl", path)
        if os.name == "nt":
            with os.add_dll_directory(str(root / "Library/bin")):
                module = module_from_spec(spec)
        else:
            module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (ImportError, OSError) as exc:
        raise ValueError("离线配准需要 PCL，请运行 python script/setup-pcl.py") from exc


def voxel(points, size=.04):
    # Center the first voxel on the cloud minimum to preserve the existing map density.
    origin = np.min(points, axis=0) - size / 2
    return pcl().voxel(points - origin, size) + origin


def level_basis(z, min_horizontal=.1):
    """Build map axes from a unit normal. Keep PCL's precision at voxel boundaries."""
    y = np.cross(z, [1., 0., 0.])
    length = np.linalg.norm(y)
    if not np.isfinite(length) or length < min_horizontal:
        raise ValueError("雷达朝向异常")
    y /= length
    return np.vstack([np.cross(y, z), y, z])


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
