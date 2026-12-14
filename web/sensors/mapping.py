"""Local indoor LiDAR mapping. No publication or robot command paths."""
import math
from contextlib import ExitStack
from heapq import merge
from itertools import islice

import numpy as np
from scipy.ndimage import find_objects

from .cloud import cloud_values
from .collector import LASER_IMU
from .local_map import icp, transform, voxel
from .bags import DATA, open_recording, recording_paths
from .schema import CLOUD, ROBOT, ROS, decode, ros_name
from .replay import scan_rows


def segments(rows):
    """Use the sensor clock, never join separate bursts by arrival time."""
    groups = []
    for row in rows:
        if not groups or not 0 < row[1] - groups[-1][-1][1] <= .55:
            groups.append([])
        groups[-1].append(row)
    return max(groups, key=len, default=[])


def scan_index(db, part):
    for arrival, row, _, header in scan_rows(db):
        if len(header) != 12 or header[:2] not in (b"\0\1", b"\0\0"):
            raise ValueError("不支持的点云消息编码")
        stamp = ROS.deserialize_cdr(header, "builtin_interfaces/msg/Time")
        if stamp.sec < 0 or stamp.nanosec >= 10**9:
            raise ValueError("点云时间戳无效")
        yield arrival, stamp.sec + stamp.nanosec / 1e9, part, row


def accelerations(db, start):
    for arrival, raw in db.execute("""
        SELECT m.timestamp, m.data FROM messages m JOIN topics t ON t.id=m.topic_id
        WHERE t.name=? AND t.type=? AND t.serialization_format='cdr'
        AND m.timestamp BETWEEN ? AND ? ORDER BY m.timestamp,m.id LIMIT 100
    """, (LASER_IMU[2:], ros_name(ROBOT[LASER_IMU]), start-250000000, start+250000000)):
        a = decode(ROBOT[LASER_IMU], raw).linear_acceleration
        yield arrival, [a.x, a.y, a.z]


def bag_scans(name, directory=DATA):
    # Only decode full point clouds for the longest continuous burst.
    with ExitStack() as stack:
        paths = recording_paths(name, directory, mapping=True)
        dbs = [stack.enter_context(open_recording(p)) for p in paths]
        rows = list(merge(*(scan_index(db, i) for i, db in enumerate(dbs)), key=lambda r: r[0]))
        if not rows:
            raise ValueError("此录包没有雷达点云")
        part = segments(rows)
        if len(part) < 3:
            raise ValueError("缺少连续点云，至少需要 3 帧")
        imu = merge(*(accelerations(db, part[0][0]) for db in dbs), key=lambda r: r[0])
        samples = [a for _, a in islice(imu, 100)]
        gravity = np.median(samples, axis=0) if samples else None
        for _, stamp, i, row in part:
            raw, = dbs[i].execute("SELECT data FROM messages WHERE id=?", (row,)).fetchone()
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
        bounds = find_objects(self.counts.any(axis=0), max_label=1)[0]
        if bounds is None:
            raise ValueError("没有可用的地面或障碍物")
        y, x = (slice(s.start-2, s.stop+2) for s in bounds)
        ground, obstacle, uncertain = self.counts[:, y, x]
        pixels = np.full(ground.shape, 127, dtype=np.uint8)
        pixels[(ground >= 3) & (obstacle == 0) & (uncertain < np.maximum(3, ground))] = 254
        pixels[obstacle >= 3] = 0
        origin = [(s.start-self.size//2)*self.resolution for s in (x, y)]
        return dict(width=pixels.shape[1], height=pixels.shape[0], origin=origin,
                    resolution=self.resolution, pixels=pixels.ravel().tolist(),
                    cells={k:int((pixels == v).sum()) for k,v in [('free',254),('occupied',0),('unknown',127)]})
