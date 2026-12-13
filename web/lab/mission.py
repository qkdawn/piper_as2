"""Pipe supervisor for the local-only MuJoCo / ROS mission. No device SDK imports."""
import base64
import hashlib
import json
import math
import os
import subprocess
import threading
import time
import uuid

from .control import Lab
from .maps import number
from .nav2 import ROOT, WORK


class MissionRunner:
    def __init__(self, work=WORK/"arena"):
        self.work = work
        self.guard = threading.RLock()
        self.worker = None
        self.run = None
        self.stopping = False
        self.frame = {}
        self.last = self.touch = time.monotonic()
        self.load()

    def artifact(self, name):
        path = self.work/name
        if path.is_symlink() or path.stat().st_size > 16*1024**2:
            raise ValueError("invalid simulation artifact")
        item = json.loads(path.read_text("utf8"))
        expected = hashlib.sha256((self.work/"room.yaml").read_bytes()+(self.work/"room.pgm").read_bytes())
        if item["id"] != expected.hexdigest():
            raise ValueError("地图已更新，请重新运行演示")
        return item

    def load(self):
        try:
            self.frame = dict(self.artifact("seed.json"), phase="offline", note="")
        except (OSError, KeyError, ValueError):
            self.frame = dict(phase="offline", note="首次启动将自动建图")

    def snapshot(self):
        with self.guard:
            self.touch = time.monotonic()
            age = self.touch-self.last
            return dict(self.frame, run=self.run, active=bool(self.worker), age=round(age, 3),
                        phase="stopping" if self.stopping else self.frame["phase"])

    def start(self, rebuild):
        with self.guard:
            if self.worker:
                raise ValueError("已有仿真进程")
            self.work.mkdir(parents=True, exist_ok=True)
            args = ["wsl.exe","-d","Ubuntu","--exec","bash","ros2_ws/run-offline.sh","mission"]
            if rebuild:
                args.append("--rebuild")
            with (self.work/"console.log").open("ab") as log:
                proc = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=log, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.run = uuid.uuid4().hex
            self.worker = proc
            self.load()
            self.frame.update(phase="boot",note="")
            self.last = self.touch = time.monotonic()
            threading.Thread(target=self.read, args=(proc,), daemon=True).start()

    def read(self, proc):
        error = ""
        try:
            for line in proc.stdout:
                if not line.startswith(b"AS2 "):
                    continue
                packet = json.loads(line[4:])
                with self.guard:
                    if (self.frame["phase"] == "mapping") != (packet["phase"] == "mapping"):
                        self.frame = {}
                    self.frame.update(packet)
                    self.last = time.monotonic()
                    if self.last-self.touch>180:
                        self.shutdown()
        except (OSError, ValueError, KeyError):
            error = "仿真数据流中断"
            self.shutdown()
        finally:
            proc.stdout.close()
            proc.stdin.close()
            code = proc.wait()
            with self.guard:
                self.worker = None
                self.load()
                if error or (code and not self.stopping):
                    self.frame.update(phase="error", note=error or "启动或运行失败，请检查 WSL 运行日志")
                self.stopping = False

    def send(self, op, **payload):
        if not self.worker or self.stopping:
            return
        try:
            self.worker.stdin.write((json.dumps(dict(op=op, **payload))+"\n").encode())
            self.worker.stdin.flush()
        except (OSError, ValueError):
            self.stopping = True

    def shutdown(self):
        with self.guard:
            if self.worker and not self.stopping:
                self.send("exit")
                self.stopping = True

    def pause(self):
        with self.guard:
            if self.frame["phase"] in ("running","planning","starting","preview"):
                self.send("pause")

    def heartbeat(self):
        with self.guard:
            if self.frame["phase"] not in ("boot","mapping","localizing"):
                self.send("ping")

    def action(self, d):
        with self.guard:
            op = d["op"]
            if op in ("launch","rebuild"):
                return self.start(op=="rebuild")
            if not self.worker or d.get("run")!=self.run or self.stopping:
                raise ValueError("仿真实例已变化")
            if op=="shutdown":
                return self.shutdown()
            phase = self.frame["phase"]
            if phase in ("boot","localizing","mapping"):
                raise ValueError("等待定位完成")
            if op in ("plan","crate") and not (op=="crate" and d.get("clear") is True):
                x, y = number(d["x"],-3.,7.), number(d["y"],-3.,3.)
                grid = self.frame["map"]
                i,j = math.floor((x-grid["x"])/grid["res"]), math.floor((y-grid["y"])/grid["res"])
                if (not 0 <= i < grid["w"] or not 0 <= j < grid["h"] or
                        base64.b64decode(grid["cells"])[j*grid["w"]+i] > 24):
                    raise ValueError("请选择地图内的已知空闲位置")
                if op=="plan":
                    if phase not in ("ready","paused","preview","arrived","blocked"):
                        raise ValueError("请先暂停当前任务")
                    return self.send(op, goal=[x,y,math.radians(number(d["yaw"],-180,180))])
                return self.send(op, point=[x,y])
            if op not in ("pause","resume","cancel","go","crate"):
                raise ValueError("不支持的导航操作")
            if op=="go" and phase!="preview":
                raise ValueError("请先预览路径")
            if op=="resume" and phase not in ("paused","blocked"):
                raise ValueError("没有待恢复的任务")
            self.send(op)


class NavigationLab(Lab):
    """Reuse the platform's single-owner lease, sequencing and expiry checks."""
    def __init__(self, file, runner=None):
        super().__init__(file)
        self.mission = runner or MissionRunner()

    def grant(self, client, reason):
        self.mission.pause()
        super().grant(client, reason)

    def drive(self, op, data):
        self.mission.action(data)

    def execute(self, data):
        result = super().execute(data)
        if data["op"] == "heartbeat":
            self.mission.heartbeat()
        return result

    def status(self):
        return dict(generation=self.generation, owner=self.clients[self.owner]["id"] if self.owner else None,
                    version=self.maps.active, observers=len(self.clients))

    def close(self):
        super().close()
        self.mission.shutdown()
