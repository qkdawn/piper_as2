"""Rebuild a local trinary grid from recorded workbench laser and pose samples."""
import json
import math
import zlib

import numpy as np

from resource_store import find, sim_db
from .mapping import Builder

BEAMS = 180
ANGLES = np.arange(BEAMS) * (2 * math.pi / BEAMS) - math.pi


def scan_frames(key):
    # One read transaction pins the sample count for the entire reconstruction.
    with sim_db(find("simulations", key)) as db:
        db.execute("BEGIN")
        info = json.loads(db.execute("SELECT doc FROM info").fetchone()[0])
        total = info["frames"]
        if info["mode"] not in ("manual", "auto", "mixed") or not info["finished"] or total < 3:
            raise ValueError("请选择已完成且至少含三帧激光的仿真记录")
        reference = None
        for (raw,) in db.execute("SELECT raw FROM frames ORDER BY n"):
            sample = json.loads(zlib.decompress(raw))
            scene = sample.get("scene", "arena"), sample.get("sceneVersion"), sample.get("run")
            if reference is not None and scene != reference:
                raise ValueError("仿真场景或运行实例发生变化，不可混合建图")
            reference = scene
            yield sample["elapsed"], sample.get("scan"), sample.get("pose"), total, total


class ScanMap(Builder):
    """Use the same evidence thresholds and map export as the 3D bag builder.

    Horizontal ranges are in metres. A 15 m no-return beam clears observed
    cells but never produces a wall. No simulator truth or stored map is read.
    """

    def add(self, stamp, ranges, pose):
        if not isinstance(stamp, (int, float)) or not math.isfinite(stamp) or stamp < 0:
            raise ValueError("仿真时间无效")
        if self.stamp is not None and stamp < self.stamp:
            raise ValueError("仿真时间发生回退")
        if stamp == self.stamp:
            return
        if not isinstance(pose, list) or len(pose) != 3 or not isinstance(ranges, list) or len(ranges) != BEAMS:
            raise ValueError("记录缺少平面位姿或 180 束激光数据")
        if any(type(x) not in (int, float) or not -1e6 < x < 1e6 for x in pose + ranges):
            raise ValueError("激光或位姿数据无效")
        distances = np.asarray(ranges, dtype=float)
        if (distances < .08).any() or (distances > 15).any():
            raise ValueError("激光数据超出仿真量程")
        x, y, yaw = pose
        if not self.poses:
            self.offset = np.floor(np.array([x, y]) / self.resolution) * self.resolution
        start = np.array([x, y]) - self.offset
        angles = ANGLES + yaw
        unit = np.stack([np.cos(angles), np.sin(angles)], axis=1)
        step = self.resolution
        # Accumulate one observation per cell per frame, including the origin.
        samples = np.arange(0., distances.max(), step * .7)
        ray, sample = np.where(samples[None, :] < distances[:, None] - step * .5)
        free = start + samples[sample, None] * unit[ray]
        hit = distances < 15.
        ends = start + distances[hit, None] * unit[hit]
        cells = np.floor(np.concatenate((free, ends)) / step).astype(int) + self.size // 2
        if len(cells) and (cells.min() < 2 or cells.max() >= self.size - 2):
            raise ValueError("超出局部地图范围，请选择更大的栅格分辨率")
        for layer, coords in enumerate((cells[:len(free)], cells[len(free):])):
            self.counts[layer, coords[:, 1], coords[:, 0]] += 1
        c, s = math.cos(yaw), math.sin(yaw)
        matrix = [[c, -s, 0, x], [s, c, 0, y], [0, 0, 1, .2285], [0, 0, 0, 1]]
        self.poses.append(dict(stamp=stamp, map_T_sensor=matrix))
        self.stamp = stamp

    def grid(self):
        # Materialise the planar cloud only when publishing a preview or final map.
        step = self.resolution
        iy, ix = np.nonzero(self.counts[1])
        xy = (np.column_stack([ix, iy]) + .5 - self.size // 2) * step + self.offset
        self.xyz = np.column_stack([xy, np.full(len(ix), .2285)]).astype("<f4")
        grid = super().grid()
        grid["origin"] = (self.offset + grid["origin"]).tolist()
        return grid
