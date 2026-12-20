"""Spool only registered scans for the optional offline display layer."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile

import numpy as np

from runtime.config.runtime_config import ROOT


class StaticLayer:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "frames.bin"
        self.stream = self.path.open("wb")
        self.stream.write(struct.pack("<4sI", b"AS2T", 0))
        self.count = 0

    def add(self, world, origin):
        self.stream.write(struct.pack("<I3d", len(world), *origin))
        np.asarray(world, dtype="<f4").tofile(self.stream)
        self.stream.write(bytes(len(world)))  # AS2T reserved mask, recomputed on replay
        self.count += 1

    def finish(self, stop):
        self.stream.seek(4)
        self.stream.write(struct.pack("<I", self.count))
        self.stream.close()
        output = self.path.with_suffix(".pcd")
        command = ["uv", "run", "--no-project", "--script",
                   str(ROOT / "script/mapping/static_cloud.py"), str(self.path), str(output)]
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
        with subprocess.Popen(command, env=env, cwd=ROOT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as worker:
            while worker.poll() is None:
                if stop.wait(.2):
                    worker.terminate()
                    return None
            if worker.returncode:
                raise ValueError("DUFOMap 处理失败，请检查 uv 和离线依赖")
        with output.open("rb") as f:
            for line in f:
                if line.strip() == b"DATA binary":
                    break
            xyz = np.fromfile(f, dtype="<f4").reshape(-1, 3)
        if not len(xyz) or not np.isfinite(xyz).all():
            raise ValueError("静态点云无效")
        return xyz

    def close(self):
        self.stream.close()
        self.tmp.cleanup()
