"""Local indoor LiDAR mapping. No publication or robot command paths."""
import math
import struct

import numpy as np

from .cloud import cloud_values
from .collector import LASER_IMU
from .local_map import icp, transform, voxel
from .bags import DATA, open_recording, recording_paths
from .schema import CLOUD, ROBOT, decode, ros_name


def segments(rows):
    """Use the sensor clock, never join separate bursts by arrival time."""
    groups = []
    for row in rows:
        if not groups or not 0 < row[1] - groups[-1][-1][1] <= .55:
            groups.append([])
        groups[-1].append(row)
    return max(groups, key=len, default=[])


def bag_scans(name, directory=DATA):
    # Stream the chosen segment. Unlike browser playback this does not cache the bag in RAM.
    yield from scan_parts(recording_paths(name, directory, mapping=True), open_recording)


def scan_parts(paths, open_part):
    rows = []
    for path in paths:
        with open_part(path) as db:
            for i, header, arrival in db.execute("""
                SELECT m.id,substr(m.data,1,12),m.timestamp FROM messages m JOIN topics t ON t.id=m.topic_id
                WHERE t.name=? AND t.type=? AND t.serialization_format='cdr' ORDER BY m.timestamp,m.id
            """, (CLOUD[2:], ros_name(ROBOT[CLOUD]))):
                if len(header) != 12 or header[:2] not in (b"\0\1", b"\0\0"):
                    raise ValueError("不支持的点云消息编码")
                sec, ns = struct.unpack_from("<iI" if header[1] else ">iI", header, 4)
                if sec < 0 or ns >= 10**9:
                    raise ValueError("点云时间戳无效")
                rows.append((i, sec + ns / 1e9, arrival, path))
    if not rows:
        raise ValueError("此录包没有雷达点云")
    rows.sort(key=lambda row: row[2])
    part = segments(rows)
    if len(part) < 3:
        raise ValueError("缺少连续点云，至少需要 3 帧")
    samples = []
    start = part[0][2]
    for path in paths:
        with open_part(path) as db:
            for (raw,) in db.execute("""
                SELECT m.data FROM messages m JOIN topics t ON t.id=m.topic_id
                WHERE t.name=? AND t.type=? AND t.serialization_format='cdr'
                AND m.timestamp BETWEEN ? AND ? ORDER BY m.timestamp LIMIT ?
            """, (LASER_IMU[2:], ros_name(ROBOT[LASER_IMU]), start-250000000, start+250000000, 100-len(samples))):
                a = decode(ROBOT[LASER_IMU], raw).linear_acceleration
                samples.append([a.x, a.y, a.z])
        if len(samples) == 100:
            break
    gravity = np.median(samples, axis=0) if samples else None
    from itertools import groupby
    for path, group in groupby(part, key=lambda row: row[3]):
        with open_part(path) as db:
            for i, stamp, _, _ in group:
                raw = db.execute("SELECT data FROM messages WHERE id=?", (i,)).fetchone()[0]
                cloud = decode(ROBOT[CLOUD], raw)
                yield stamp, cloud_values(cloud, 120000), gravity, len(part), len(rows)


def level(points, gravity):
    # The AS2 LiDAR in the reference recordings has +Y approximately up. Verify the floor even when an IMU is present.
    up = np.array(gravity if gravity is not None else [0., 0., 0.], dtype=float)
    if up.shape != (3,) or not 7 < np.linalg.norm(up) < 12:
        up = np.array([0., 1., 0.])
    up = up / np.linalg.norm(up)
    heights = points @ up
    hist, edges = np.histogram(heights, bins=32, range=(-.75, -.11))
    z = edges[hist.argmax()] + .01
    normal = up
    for tolerance in (.07, .045, .035):
        keep = points[np.abs(points @ normal - z) < tolerance]
        if len(keep) < 100:
            raise ValueError("未检测到足够的地面点")
        _, eig = np.linalg.eigh(np.cov(keep.T))
        normal = eig[:, 0]
        if normal @ up < 0:
            normal *= -1
        z = float(np.median(keep @ normal))
    if normal @ up < .97 or not -.78 < z < -.09:
        raise ValueError("地面估计不稳定，请检查雷达和 IMU")
    y = np.cross(normal, [1., 0., 0.])
    if np.linalg.norm(y) < .1:
        raise ValueError("雷达朝向异常")
    y /= np.linalg.norm(y)
    pose = np.eye(4)
    pose[:3, :3] = np.vstack([np.cross(y, normal), y, normal])
    pose[2, 3] = -z
    return pose


def align(points, reference, seed):
    """PCL scan-to-local-map ICP with overlap and motion checks."""
    sample = voxel(points, .04)
    if len(sample) < 100 or np.linalg.eigvalsh(np.cov(sample.T))[0] < .001:
        raise ValueError("可用空间特征不足")
    pose, error, _, _ = icp(sample, reference, seed, [(.32, 9), (.125, 12)],
        overlap=.60, distinct=.28, tolerance=.0005, failure="相邻点云重叠不足")
    if (error > .065 or np.linalg.norm(pose[:3, 3]-seed[:3, 3]) > .45
            or np.trace(pose[:3, :3] @ seed[:3, :3].T) < 2.84):
        raise ValueError("点云配准不可靠")
    return pose, error


class Builder:
    # Independent votes per scan. Never label unobserved space as free.
    size = 896

    def __init__(self, resolution):
        if resolution not in (.05, .1):
            raise ValueError("请选择 5 或 10 厘米分辨率")
        self.resolution = resolution
        self.counts = np.zeros((3, self.size, self.size), dtype=np.uint32)
        self.pose = self.stamp = self.reference = None
        self.xyz = np.empty((0, 3), dtype=np.float32)
        self.poses = []
        self.error = None

    def add(self, stamp, xyz, gravity):
        if not math.isfinite(stamp) or stamp < 0:
            raise ValueError("无效点云时间")
        if self.stamp is not None and not 0 < stamp-self.stamp <= .85:
            raise ValueError("雷达时间不连续")
        points = xyz[:, :3]
        distance = np.linalg.norm(points, axis=1)
        points = points[(distance > .27) & (distance < 12)].astype(float)
        if len(points) < 300:
            raise ValueError("有效点云不足")
        if self.pose is None:
            pose = level(points, gravity)
        else:
            pose, error = align(points, self.reference, self.pose)
        world = transform(points, pose)
        x, y = (np.floor(world[:, :2] / self.resolution).astype(int) + self.size // 2).T
        if min(x.min(), y.min()) < 2 or max(x.max(), y.max()) >= self.size - 2:
            raise ValueError("达到局部地图范围")
        z = world[:, 2]
        near = (np.linalg.norm(world[:, :2] - pose[:2, 3], axis=1) < .70) & (z < .25)
        masks = (abs(z) <= .055, (z >= .1) & (z <= 1.2) & ~near,
                 ((z > .055) & ((z < .1) | near)) | (z < -.08))
        scan = voxel(world, .04)
        cloud = voxel(np.vstack([self.xyz, scan]), self.resolution).astype('<f4')
        if len(cloud) > 400000:
            raise ValueError("已达到局部点云容量")
        cells = y * self.size + x
        for layer, mask in zip(self.counts, masks):
            layer.flat[np.unique(cells[mask])] += 1
        self.error = None if self.pose is None else error
        self.pose, self.stamp = pose, stamp
        self.poses.append(dict(stamp=stamp, map_T_sensor=pose.tolist()))
        self.xyz = cloud
        recent = scan if self.reference is None else np.vstack([scan, self.reference])
        self.reference = voxel(recent, .04)
        if len(self.reference) > 45000:
            local = np.linalg.norm(self.reference - pose[:3, 3], axis=1)
            self.reference = self.reference[np.argpartition(local, 44999)[:45000]]

    def grid(self):
        mask = self.counts.any(axis=0)
        y, x = np.where(mask)
        if not len(x):
            raise ValueError("没有可用的地面或障碍物")
        a, b = x.min()-2, y.min()-2
        ground, obstacle, uncertain = self.counts[:, b:y.max()+3, a:x.max()+3]
        pixels = np.full(ground.shape, 127, dtype=np.uint8)
        pixels[(ground >= 3) & (obstacle == 0) & (uncertain < np.maximum(3, ground))] = 254
        pixels[obstacle >= 3] = 0
        origin = [(int(i)-self.size//2)*self.resolution for i in (a, b)]
        return dict(width=pixels.shape[1], height=pixels.shape[0], origin=origin,
                    resolution=self.resolution, pixels=pixels.ravel().tolist(),
                    cells={k:int((pixels == v).sum()) for k,v in [('free',254),('occupied',0),('unknown',127)]})
