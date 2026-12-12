"""Read-only map products and a single bounded, isolated ComputePathToPose job."""
import base64
import hashlib
import json
import math
from pathlib import Path
import subprocess
import threading

from .maps import number

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".cache/ros-lab/runtime"


class Preview:
    def __init__(self, work=WORK, runner=subprocess.run):
        self.work, self.runner = work, runner
        self.thread = None
        self.error = ""
        self.goal = None

    def read(self, file):
        path = self.work / file
        if path.is_symlink() or path.stat().st_size > 2**20:
            raise ValueError("无效地图文件")
        return path.read_bytes()

    def snapshot(self):
        running = bool(self.thread and self.thread.is_alive())
        try:
            grid = json.loads(self.read("grid.json"))
            key = hashlib.sha256(self.read("room.yaml")+self.read("room.pgm")).hexdigest()
            if (grid["source"] != "slam_toolbox" or grid["simulation"] is not True or
                    grid["id"] != key or grid["origin"][2] != 0 or
                    grid["width"]*grid["height"] != len(base64.b64decode(grid["pixels"], validate=True))):
                raise ValueError
        except (OSError, KeyError, IndexError, ValueError, TypeError):
            return dict(available=False, running=running, error="请先运行隔离建图实验")
        try:
            plan = json.loads(self.read("preview.json"))
            if plan["id"] != key or plan["source"] != "nav2_navfn" or plan["simulation"] is not True:
                plan = None
        except (OSError, KeyError, ValueError, TypeError):
            plan = None
        return dict(available=True, grid=grid, preview=plan, running=running, error=self.error,
                    requested=self.goal)

    def start(self, data):
        state = self.snapshot()
        if state["running"] or not state["available"] or state["grid"]["id"] != data["map_id"]:
            raise ValueError("地图不可用、版本过期或已有规划任务")
        m = state["grid"]
        x = number(data["x"], -100., 100.)
        y = number(data["y"], -100., 100.)
        yaw = math.radians(number(data["yaw"], -180, 180))
        i = math.floor((x-m["origin"][0])/m["resolution"])
        j = math.floor((y-m["origin"][1])/m["resolution"])
        if (not 0 <= i < m["width"] or not 0 <= j < m["height"] or
                base64.b64decode(m["pixels"])[(m["height"]-1-j)*m["width"]+i] != 254):
            raise ValueError("请选择已知空闲栅格")
        args = ["wsl.exe", "-d", "Ubuntu", "--exec", "bash", "ros2_ws/run-offline.sh",
                "localization", "--revision", m["id"], "--goal", str(x), str(y), str(yaw)]
        self.goal, self.error = [x, y, yaw], ""
        self.thread = threading.Thread(target=self.run, args=(args,), daemon=True)
        self.thread.start()

    def run(self, args):
        try:
            self.runner(args, cwd=ROOT, timeout=300, check=True, stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            self.error = "本次预览未完成，请检查 WSL 环境、定位和规划日志"
