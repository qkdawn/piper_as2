"""RTAB-Map native mapping process adapter for local isolated surveys."""
import math
from pathlib import Path
import shutil
import tempfile

import numpy as np

from .memory import Memory
from .lio_map import RESOLUTION


def install(stage, target):
    # Atomic first publication. Never replace a database containing later sessions.
    target.mkdir(parents=True, exist_ok=True)
    if not (target/"memory.db").exists():
        with tempfile.TemporaryDirectory(dir=target) as tmp:
            import os
            copy = Path(tmp)/"memory.db"
            shutil.copyfile(stage/"memory.db", copy)
            os.link(copy, target/"memory.db")


class RtabSurvey:
    def __init__(self, mount, prior=None):
        self.temp = tempfile.TemporaryDirectory(prefix="as2-survey-", dir="/tmp")
        self.folder = Path(self.temp.name)
        if prior:
            shutil.copyfile(prior/"memory.db", self.folder/"memory.db")
        self.mem = Memory(self.folder, mapping=mount)
        self.last = self.image = self.version = None
        self.origin = None

    def add(self, stamp, pose, body):
        if self.mem.error:
            raise RuntimeError(self.mem.error)
        if (not self.last or math.dist(self.last[:2], pose[:2]) >= .08
                or abs(math.remainder(pose[2]-self.last[2], math.tau)) >= .12):
            if self.mem.offer(stamp, pose, pose, body):
                self.last = tuple(pose)
        return self.read()

    def read(self):
        path = self.folder/"grid.bin"
        if not path.exists() or path.stat().st_mtime_ns == self.version:
            return False
        self.version = path.stat().st_mtime_ns
        raw = path.read_bytes()
        x,y,h,w = np.frombuffer(raw, "<f8", 4)
        self.image = np.frombuffer(raw, np.int8, offset=32).reshape(int(h),int(w))
        self.origin = np.array([x,y])/RESOLUTION
        return True

    def pixels(self):
        return self.image

    def finish(self, stage):
        self.mem.close()
        if self.mem.error or self.mem.dropped or not self.mem.sent:
            raise RuntimeError(self.mem.error or f"Incomplete RTAB-Map keyframe stream: {self.mem.sent} sent, {self.mem.dropped} dropped")
        if self.mem.stats["nodesBefore"] and not self.mem.stats["joins"]:
            raise RuntimeError("RTAB-Map 未关联历史地图，保留原图")
        self.version = None
        if not self.read() or not np.isin(self.image, [-1,0,100]).all():
            raise ValueError("Invalid RTAB-Map occupancy map")
        for name in ("memory.db", "session.txt", "status.json"):
            shutil.copyfile(self.folder/name, stage/name)
        sessions = {}
        for line in (self.folder/"session.txt").read_text().splitlines():
            if line.startswith("trace "):
                _, key, x, y = line.split()
                sessions.setdefault(key, []).append([float(x), float(y)])
        self.traces = list(sessions.values())
        xyz = np.fromfile(self.folder/"xyz.bin", "<f4").reshape(-1,3)
        # Preserve the existing PCD voxel resolution and binary interchange format.
        keys = np.floor(xyz/.065).astype("<i4").view("V12").ravel()
        return xyz[np.unique(keys, return_index=True)[1]]

    def close(self):
        self.mem.close()
        if not self.mem.thread.is_alive():
            self.temp.cleanup()
