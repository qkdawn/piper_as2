"""Pipe supervisor for the local-only MuJoCo / ROS mission. No device SDK imports."""
import base64
import hashlib
import json
import math
import subprocess
import threading
import time
import uuid

from pathlib import Path
from . import number

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".cache/ros-lab/runtime"


class MissionRunner:
    def __init__(self, work=WORK/"arena"):
        self.work = work
        self.guard = threading.RLock()
        self.worker = None
        self.run = None
        self.revision = 0
        self.watch = None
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

    def snapshot(self, watch=None):
        with self.guard:
            if watch and watch == self.watch:
                self.send("ping")
            self.touch = time.monotonic()
            age = self.touch-self.last
            return dict(self.frame, run=self.run, revision=self.revision, active=bool(self.worker), age=round(age, 3),
                        phase="stopping" if self.stopping else self.frame["phase"])

    def start(self, rebuild):
        with self.guard:
            if self.worker:
                raise ValueError("已有仿真进程")
            self.work.mkdir(parents=True, exist_ok=True)
            args = ["wsl.exe","-d","AS2-ROS2","--exec","bash","ros2_ws/run-offline.sh","mission"]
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
                self.watch = None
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

    def request(self, data):
        """Serialize changes to the current simulation. Only motion needs a watchdog."""
        with self.guard:
            try:
                op = data["op"]
                if type(data.get("revision")) is not int:
                    raise ValueError("导航页面版本过旧，请刷新页面后重新选点")
                age = time.time()*1000 - number(data["sent_ms"],0,1e15)
                if not -100 <= age <= 1000 or data.get("run") != self.run:
                    raise ValueError("仿真指令已过期")
                if data["revision"] != self.revision:
                    raise ValueError("任务已变化，请确认当前目标后重试")
                self.action(data)
                self.revision += 1
                if op in ("go", "resume"):
                    self.watch = uuid.uuid4().hex
                    return 200, {"watch": self.watch, "revision": self.revision}
                if op != "crate":
                    self.watch = None
                return 200, {"revision": self.revision}
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                return 409, {"error": str(exc) if isinstance(exc, ValueError) else "导航参数无效"}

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
            if op == "drive":
                vx, vy, wz = number(d["vx"], -1, 1), number(d["vy"], -1, 1), number(d["wz"], -2, 2)
                if math.hypot(vx, vy) > 1.01 or d["gait"] not in ("walk", "trot", "high"):
                    raise ValueError("无效的模拟步态或速度")
                if type(d["down"]) is not bool or (d["down"] and any((vx, vy, wz))):
                    raise ValueError("趴下时不能移动")
                return self.send("drive", velocity=[vx, vy, wz], gait=d["gait"], down=d["down"])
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
