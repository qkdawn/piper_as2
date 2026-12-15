"""Pipe supervisor for the local-only MuJoCo / ROS mission. No device SDK imports."""
import base64
import hashlib
import json
import math
import queue
import re
import shutil
import threading
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from runtime_config import ROOT, ROS_DISTRO
from .scenes import metadata
from worker_io import launch, read_lines, send_line, stop_worker, worker_health

WORK = ROOT / ".cache/ros-lab/lyrical/runtime"
MISSION = ("wsl.exe", "-d", ROS_DISTRO, "--exec", "bash", "ros2_ws/run-offline.sh", "--lyrical", "mission")


class NavigationCommand(BaseModel):
    # Operation-specific arguments are validated after the revision and run checks.
    model_config = ConfigDict(strict=True, extra="allow")
    op: str


class CommandVersion(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    revision: int
    sent_ms: float = Field(ge=0, le=1e15)


class Drive(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    vx: float = Field(ge=-1, le=1)
    vy: float = Field(ge=-1, le=1)
    wz: float = Field(ge=-2, le=2)
    down: bool
    gait: Literal["walk", "trot", "high"]


class Point(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    x: float = Field(ge=-3000, le=3000)
    y: float = Field(ge=-3000, le=3000)


class Goal(Point):
    yaw: float = Field(ge=-180, le=180)

    def pose(self):
        return [self.x, self.y, math.radians(self.yaw)]


class Station(Point):
    # An explicit null selects the incoming path tangent. Zero is a fixed eastward heading.
    yaw: float | None = Field(ge=-180, le=180)

    def pose(self):
        return [self.x, self.y, None if self.yaw is None else math.radians(self.yaw)]


class Patrol(BaseModel, strict=True):
    waypoints: list[Station] = Field(min_length=2, max_length=16)
    loops: int = Field(default=1, ge=1, le=8)


def navigation_map(scene, frame):
    """Bind map coordinates to both the persisted occupancy files and the physical scene."""
    if not frame.get("map") or frame["phase"] in ("mapping", "error"):
        return None
    # Older indoor seed files used 'scene' for the SHA-256 of the arena MJCF.
    version = frame.get("sceneVersion") or frame.get("scene")
    digest = frame.get("id")
    if not all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in (version, digest)):
        return None
    if scene.get("version", version) != version:
        return None
    # room.yaml covers scale and origin. The scene hash also covers the mesh transform.
    key = f"map/{scene['id']}/{version}/{digest}"
    return hashlib.sha256(key.encode()).hexdigest()


def stationary(frame):
    return abs(frame.get("speed", math.inf)) < .02 and abs(frame.get("yaw_rate", math.inf)) < .02


def check_positions(grid, points):
    """Check every target against the same occupancy grid before writing to the pipe."""
    if not grid or grid["res"] <= 0:
        raise ValueError("请等待地图加载完成")
    width, height = grid["w"], grid["h"]
    cells = base64.b64decode(grid["cells"], validate=True)
    if len(cells) != width * height:
        raise ValueError("地图数据不完整")
    for index, point in enumerate(points, 1):
        i = math.floor((point.x - grid["x"]) / grid["res"])
        j = math.floor((point.y - grid["y"]) / grid["res"])
        if not 0 <= i < width or not 0 <= j < height or cells[j * width + i] > 24:
            prefix = f"第 {index} 个巡检点无效，" if len(points) > 1 else ""
            raise ValueError(prefix + "请选择地图内的已知空闲位置")


class MissionRunner:
    def __init__(self, work=WORK/"arena"):
        self.indoor = work
        self.scene = metadata("arena")
        self.work = work
        self.guard = threading.RLock()
        self.worker = None
        self.closed = False
        self.run = None
        self.revision = 0
        self.watch = None
        self.stopping = False
        self.frame = {}
        self.last = self.touch = time.monotonic()
        self.load()

    def health(self):
        with self.guard:
            error = self.frame["note"] if self.frame["phase"] == "error" else ""
            return worker_health(self.worker, shutil.which("wsl.exe") is not None, error, stopping=self.stopping)

    def artifact(self, name):
        path = self.work/name
        if path.is_symlink() or path.stat().st_size > (16 if self.scene["id"]=="arena" else 128)*1024**2:
            raise ValueError("invalid simulation artifact")
        item = json.loads(path.read_text("utf8"))
        expected = hashlib.sha256((self.work/"room.yaml").read_bytes()+(self.work/"room.pgm").read_bytes())
        if not isinstance(item, dict) or item.get("id") != expected.hexdigest():
            raise ValueError("地图已更新，请重新运行演示")
        if self.scene["id"] != "arena" and item.get("sceneVersion") != self.scene["version"]:
            raise ValueError("场景已更新，请重新建图")
        return item

    def has_replay(self):
        try:
            return bool(self.artifact("demo.json")["frames"])
        except (OSError, KeyError, ValueError):
            return False

    def load(self):
        self.replay_available = self.has_replay()
        try:
            self.frame = dict(self.artifact("seed.json"), phase="offline", note="")
        except (OSError, KeyError, ValueError):
            self.frame = dict(phase="offline", note="首次启动将自动建图")
        if self.scene["id"] != "arena":
            self.frame.setdefault("truth", [0., 0., 0.])
            self.frame.setdefault("pose", [0., 0., 0.])
            self.frame.setdefault("walls", [])

    def select(self, key):
        if self.worker or self.stopping or self.closed:
            raise ValueError("请先结束当前仿真")
        self.scene = metadata(key)
        self.work = self.indoor if key == "arena" else self.indoor.parent/"mines"/key
        self.run = self.watch = None
        self.load()

    def snapshot(self, watch=None):
        with self.guard:
            if watch and watch == self.watch:
                self.send("ping")
            self.touch = time.monotonic()
            age = self.touch-self.last
            map_id = navigation_map(self.scene, self.frame)
            return dict(self.frame, run=self.run, revision=self.revision, replay_available=self.replay_available,
                        scene=self.scene["id"], sceneVersion=self.scene.get("version"),
                        mapId=map_id, mapFrame="map" if map_id else None,
                        active=bool(self.worker), age=round(age, 3),
                        phase="stopping" if self.stopping else self.frame["phase"])

    def start(self, rebuild, manual=False):
        with self.guard:
            if self.closed:
                raise ValueError("服务已关闭")
            if self.worker:
                raise ValueError("已有仿真进程")
            self.work.mkdir(parents=True, exist_ok=True)
            args = list(MISSION)
            if self.scene["id"] != "arena":
                if metadata(self.scene["id"])["version"] != self.scene["version"]:
                    raise ValueError("场景已更新，请重新选择")
                args.extend(["--scene", self.scene["id"], "--version", self.scene["version"]])
            if rebuild:
                args.append("--rebuild")
            if manual:
                args.append("--manual-survey")
            self.load()
            try:
                with (self.work / "console.log").open("ab") as log:
                    proc = launch(args, cwd=ROOT, stderr=log)
            except OSError:
                self.frame.update(phase="error", note="无法启动仿真，请检查 WSL")
                raise
            self.run = uuid.uuid4().hex
            self.worker = proc
            self.frame.update(phase="boot",note="")
            self.last = self.touch = time.monotonic()
            self.reader = threading.Thread(target=self.read, args=(proc,), daemon=True)
            try:
                self.reader.start()
            except RuntimeError:
                self.worker = None
                stop_worker(proc)
                raise

    def read(self, proc):
        error = ""
        try:
            inbox = read_lines(proc.stdout)
            while not self.stopping:
                if time.monotonic() - self.last > 120:
                    error = "仿真进程超时"
                    break
                try:
                    line = inbox.get(timeout=1)
                except queue.Empty:
                    continue
                if line is None:
                    break
                if not line.startswith(b"AS2 "):
                    continue
                packet = json.loads(line[4:])
                with self.guard:
                    if (self.frame["phase"] == "mapping") != (packet["phase"] == "mapping"):
                        self.frame = {}
                        self.replay_available = False
                    self.frame.update(packet)
                    self.last = time.monotonic()
                    if self.last-self.touch>180:
                        self.shutdown()
        except (OSError, ValueError, KeyError, TypeError):
            error = "仿真数据流中断"
        finally:
            stop_worker(proc, timeout=8)
            with self.guard:
                self.worker = None
                self.watch = None
                self.load()
                if error or not self.stopping:
                    self.frame.update(phase="error", note=error or "启动或运行失败，请检查 WSL 运行日志")
                self.stopping = False

    def send(self, op, **payload):
        if not self.worker or self.stopping:
            return
        try:
            send_line(self.worker, json.dumps(dict(op=op, **payload)))
        except (OSError, ValueError):
            self.stopping = True

    def shutdown(self):
        with self.guard:
            if self.worker and not self.stopping:
                self.send("exit")
                self.stopping = True

    def close(self):
        with self.guard:
            self.closed = True
            if not self.worker:
                return
            self.shutdown()
            reader = self.reader
        reader.join(timeout=16)

    def request(self, data):
        """Serialize changes to the current simulation. Only motion needs a watchdog."""
        with self.guard:
            try:
                op = data["op"]
                version = CommandVersion.model_validate(data)
                age = time.time() * 1000 - version.sent_ms
                if not -100 <= age <= 1000 or data.get("run") != self.run:
                    raise ValueError("仿真指令已过期")
                if version.revision != self.revision:
                    raise ValueError("任务已变化，请确认当前目标后重试")
                self.action(data)
                self.revision += 1
                if op in ("go", "resume") and self.frame["phase"] != "mapping":
                    self.watch = uuid.uuid4().hex
                    return 200, {"watch": self.watch, "revision": self.revision}
                if op != "crate":
                    self.watch = None
                return 200, {"revision": self.revision}
            except ValidationError as exc:
                issue = exc.errors()[0]
                message = {"revision": "导航页面版本过旧，请刷新页面后重新选点",
                           "loops": "巡检圈数必须为 1 至 8 的整数",
                           "down": "趴下时不能移动", "gait": "无效的模拟步态或速度"}
                default = "导航参数无效" if issue["type"] == "missing" else "参数超出范围"
                if issue["loc"][0] == "waypoints":
                    if len(issue["loc"]) == 1:
                        return 409, {"error": "请选择 2 至 16 个巡检点"}
                    return 409, {"error": f"第 {issue['loc'][1] + 1} 个巡检点的坐标或朝向无效"}
                return 409, {"error": message.get(issue["loc"][0], default)}
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                return 409, {"error": str(exc) if isinstance(exc, ValueError) else "导航参数无效"}

    def action(self, d):
        with self.guard:
            op = d["op"]
            if op == "scene":
                return self.select(d["scene"])
            if op == "survey" and self.scene["id"] != "arena":
                return self.start(True, manual=True)
            if op in ("launch","rebuild"):
                return self.start(op=="rebuild")
            if not self.worker or d.get("run")!=self.run or self.stopping:
                raise ValueError("仿真实例已变化")
            if op=="shutdown":
                return self.shutdown()
            phase = self.frame["phase"]
            # A page switch can precede the first ROS packet. Queue a brake
            # even then. A localized startup ignores it and never starts moving.
            if op == "pause" and phase == "boot":
                return self.send(op)
            if phase == "mapping" and self.frame.get("autoSurvey"):
                if op == "pause" or (op == "resume" and self.frame.get("surveyPaused")):
                    return self.send(op)
                raise ValueError("请先完成自动扫描或结束仿真")
            if op in ("plan", "patrol", "go", "resume", "relocalize") and ("mapId" in d or "mapFrame" in d):
                expected = navigation_map(self.scene, self.frame)
                if not expected or d.get("mapId") != expected or d.get("mapFrame") != "map":
                    raise ValueError("地图版本或坐标系不匹配，请重新选择巡检任务")
            if phase == "mapping" and self.frame.get("manualMapping"):
                if op == "save_map":
                    if not self.frame.get("map"):
                        raise ValueError("请等待首张地图")
                    return self.send(op)
                if op == "pause":
                    return self.send(op)
                if op != "drive" or d.get("down") is not False:
                    raise ValueError("请先保存地图并定位")
            elif phase in ("boot","localizing","mapping"):
                raise ValueError("等待定位完成")
            if op == "relocalize":
                if phase not in ("ready", "arrived", "paused", "blocked", "preview") or not stationary(self.frame):
                    raise ValueError("请先暂停任务并等待机器人停稳")
                if not navigation_map(self.scene, self.frame):
                    raise ValueError("请先建图并保存地图")
                return self.send(op)
            if op == "drive":
                if phase not in ("manual", "mapping") and (
                        phase not in ("ready", "arrived", "paused") or not stationary(self.frame)):
                    raise ValueError("请先暂停任务并等待机器人停稳")
                drive = Drive.model_validate(d)
                if math.hypot(drive.vx, drive.vy) > 1.01:
                    raise ValueError("无效的模拟步态或速度")
                velocity = [drive.vx, drive.vy, drive.wz]
                if drive.down and any(velocity):
                    raise ValueError("趴下时不能移动")
                return self.send("drive", velocity=velocity, gait=drive.gait, down=drive.down)
            if op in ("plan", "patrol"):
                if phase not in ("ready", "paused", "preview", "arrived", "blocked"):
                    raise ValueError("请先暂停当前任务")
                patrol = Patrol.model_validate(d) if op == "patrol" else None
                goals = patrol.waypoints if patrol else [Goal.model_validate(d)]
                check_positions(self.frame.get("map"), goals)
                if patrol:
                    return self.send(op, waypoints=[goal.pose() for goal in goals], loops=patrol.loops)
                return self.send(op, goal=goals[0].pose())
            if op == "crate" and d.get("clear") is not True:
                point = Point.model_validate(d)
                check_positions(self.frame.get("map"), [point])
                return self.send(op, point=[point.x, point.y])
            if op not in ("pause","resume","cancel","go","crate"):
                raise ValueError("不支持的导航操作")
            if op=="go" and phase!="preview":
                raise ValueError("请先预览路径")
            if op=="resume" and phase not in ("paused","blocked"):
                raise ValueError("没有待恢复的任务")
            self.send(op)
