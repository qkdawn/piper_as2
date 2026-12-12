"""One local simulation session, many observers, one command authority. No hardware imports."""
from copy import deepcopy
import math
import secrets
import threading
import time

from .maps import Grid, Scenes, label, number, point
from .quest import Quest
from .episodes import Episodes
from .nav2 import Preview


def wrap(yaw):
    return (yaw+math.pi) % (2*math.pi)-math.pi


class Lab:
    LEASE = 2.
    INPUT_TTL = .28

    def __init__(self, file, clock=time.monotonic, wall=time.time):
        self.lock = threading.Lock()
        self.closed = False
        self.maps = Scenes(file)
        self.episodes = Episodes(self.maps.file.parent / "episodes")
        self.nav2 = Preview()
        self.now, self.wall = clock, wall
        self.last = clock()
        self.clients = {}
        self.owner = None
        self.generation = 0
        self.last_seq = -1
        self.events = []
        self.plan_count = 0
        self.reset()

    def reset(self):
        self.run_id = secrets.token_hex(16)
        self.started = self.now()
        self.revision = 0
        self.quest = Quest()
        m = self.maps.current
        self.pose = [*m["start"], math.radians(m["yaw"])]
        self.obstacles = set()
        self.grid = Grid(m)
        self.localized = True
        self.goal = self.preview = None
        self.pause("测试场景就绪")

    def pause(self, why):
        self.quest.reset()
        self.source = "idle"
        self.velocity = [0., 0., 0.]
        self.route = []
        self.reason = why
        self.phase = "paused" if self.goal else "idle"

    def grant(self, client, reason):
        self.pause(reason)
        self.episodes.capture(self, "grant")
        self.owner = client
        self.generation += 1
        self.last_seq = -1
        self.until = self.now()+self.LEASE

    def cell(self):
        return tuple(round(x) for x in self.pose[:2])

    def update(self):
        now = self.now()
        delta, self.last = now-self.last, now
        if self.owner and now >= self.until:
            self.grant(None, "会话超时，已锁定")
        if self.source not in ("idle", "route") and now >= self.input_until:
            self.pause("输入超时，已停止")
        if self.source != "idle" and delta > .55:
            self.pause("模拟时钟中断，已暂停")
        while delta > 1e-9 and self.source != "idle":
            dt = min(.02, delta)
            delta -= dt
            self.step(dt)

    def step(self, dt):
        x, y, yaw = self.pose
        cell = self.cell()
        limit = self.grid.speed(cell)
        scale = self.maps.current["resolution"]
        c, s = math.cos(yaw), math.sin(yaw)
        if self.source == "route":
            if self.route:
                u, v = self.route[0]
                dist = math.hypot(u-x, v-y)
                limit = min(limit, self.grid.speed((u, v)))
                d = min(dist, limit*dt/scale)
                dx, dy = (u-x)*d/max(dist, 1e-9), (v-y)*d/max(dist, 1e-9)
                if d >= dist:
                    self.route.pop(0)
                turn = 0.
            else:
                angle = wrap(math.radians(self.goal["target"][2])-yaw)
                if abs(angle) < 1e-6:
                    self.goal = None
                    self.pause("模拟到达")
                    self.phase = "arrived"
                    return
                turn = max(-dt, min(dt, angle))
                dx = dy = 0.
        else:
            vx, vy, spin = self.velocity
            k = dt/scale * min(1, limit/max(1e-9, math.hypot(vx, vy)))
            dx, dy, turn = k*(c*vx-s*vy), k*(s*vx+c*vy), spin*dt
        end = (round(x+dx), round(y+dy))
        if not self.grid.edge(cell, end):
            self.pause("测试障碍限制移动")
            return
        self.pose = [x+dx, y+dy, wrap(yaw+turn)]

    def target(self, name):
        target = self.maps.current["goals"].get(label(name))
        if target is None:
            raise ValueError("目标不存在")
        return dict(name=name, target=target, version_id=self.maps.active)

    def plan(self, goal):
        if not self.localized or goal["version_id"] != self.maps.active:
            raise ValueError("定位无效或地图版本已改变，请重新确认")
        result = self.grid.plan(self.cell(), goal["target"][:2])
        return dict(result, **{"goal": goal})

    def drive(self, op, data):
        if op == "nav_preview":
            if self.source != "idle":
                raise ValueError("请先暂停模拟")
            self.nav2.start(data)
        elif op == "record":
            self.episodes.begin(self)
        elif op == "finish":
            if self.episodes.error:
                self.episodes.save()
            elif not self.episodes.active:
                raise ValueError("当前未录制")
        elif op == "pause":
            self.pause("已暂停")
        elif op == "cancel":
            self.goal = self.preview = None
            self.pause("任务已取消")
        elif op == "localize":
            self.pause("定位状态变更")
            self.localized = data["valid"] is True
            self.preview = None
        elif op == "obstacle":
            p = point(self.maps.current, data["point"])
            obs = self.obstacles ^ {p}
            grid = Grid(self.maps.current, obs)
            if self.cell() not in grid.free:
                raise ValueError("障碍太靠近当前位置")
            self.pause("环境变化，请重新规划")
            self.obstacles, self.grid, self.preview = obs, grid, None
        elif op in ("new", "goal", "remove_goal", "zone", "remove_zone", "select"):
            if self.episodes.active:
                raise ValueError("录制时不可更换地图")
            if self.source != "idle" or self.goal:
                raise ValueError("先停止并取消当前任务再更改地图")
            old = self.maps.current
            self.maps.edit(data["version"], op, data)
            if self.maps.current is not old:
                self.reset()
        elif op == "preview":
            if self.source != "idle" or self.goal:
                raise ValueError("请先取消正在保留的目标")
            self.preview = self.plan(self.target(data["name"]))
            self.reason = "仅预览，未执行"
        elif op in ("start", "resume"):
            if self.source != "idle" or not self.localized:
                raise ValueError("请先停止并检查模拟定位")
            if op == "resume":
                if not self.goal:
                    raise ValueError("没有暂停中的目标")
                goal = self.goal
            else:
                goal = self.target(data["name"])
                if self.goal or not self.preview or self.preview["goal"] != goal:
                    raise ValueError("请先预览当前目标")
            plan = self.plan(goal)
            self.plan_count += 1
            self.goal, self.preview = goal, plan
            self.route = list(plan["points"])
            self.source, self.phase, self.reason = "route", "running", "运动学模拟"
        elif op == "takeover":
            self.pause("人工接管，已撤销旧输出")
        elif op == "mapping":
            if self.source != "idle" or data["base_hand"] not in ("left", "right"):
                raise ValueError("先暂停，再选择底盘手柄")
            self.quest.base_hand = data["base_hand"]
            self.pause("手柄分工已切换，请重新接合")
        elif op == "input":
            source = data["source"]
            if source not in ("browser", "policy", "nav2", "quest"):
                raise ValueError("未知输入源")
            if self.source not in ("idle", source):
                raise ValueError("请先显式接管")
            if not self.localized:
                raise ValueError("模拟定位无效")
            if source == "quest":
                try:
                    v = self.quest.read(data["packet"], self.now())
                except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
                    self.grant(None, "手柄输入中断，控制已锁定")
                    raise ValueError(str(exc) if isinstance(exc, ValueError) else "无效手柄数据") from exc
            else:
                v = data["velocity"]
            if not isinstance(v, list) or len(v) != 3:
                raise ValueError("速度格式错误")
            self.velocity = [number(n, -1., 1.) for n in v]
            self.source, self.input_until = source, self.now()+self.INPUT_TTL
            self.preview = None
            self.reason = "Quest 双手模拟" if source == "quest" else "模拟速度输入"
        else:
            raise ValueError("未知操作")

    def execute(self, data):
        op = data["op"]
        now = self.now()
        if op == "join":
            if len(self.clients) >= 64:
                raise ValueError("观察席已满")
            key = secrets.token_urlsafe(24)
            self.clients[key] = dict(id=secrets.token_hex(4), name=label(data["name"]), seen=now)
            return dict(token=key, id=self.clients[key]["id"])
        token = data["token"]
        if token not in self.clients:
            raise ValueError("会话已失效，请重新加入")
        self.clients[token]["seen"] = now
        if op == "observe":
            return {}
        if type(data["generation"]) is not int or self.generation != data["generation"]:
            raise ValueError("已切换会话")
        if op == "acquire":
            if self.owner:
                raise ValueError("已有操作员")
            self.grant(token, "已授权，等待操作")
        else:
            if self.owner != token:
                raise ValueError("仅当前操作员可以操作")
            if type(data["seq"]) is not int or data["seq"] <= self.last_seq:
                raise ValueError("重复或乱序")
            stamp = number(data["sent_ms"], 0, 1e15)
            if not -100 <= self.wall()*1000-stamp <= (250 if op == "input" else 1000):
                raise ValueError("请求已过期")
            self.last_seq = data["seq"]
            if op == "heartbeat":
                self.until = now+self.LEASE
                self.episodes.capture(self, op)
                return {}
            if op == "release":
                self.grant(None, "已释放控制权")
            elif op == "handoff":
                other = next((k for k, v in self.clients.items() if v["id"] == data["to"]), None)
                if not other or other == token or now-self.clients[other]["seen"] > self.LEASE:
                    raise ValueError("交接对象不可用")
                self.grant(other, "已交接，请重新接合")
            else:
                if data["version"] != self.maps.active:
                    raise ValueError("地图版本过期")
                self.drive(op, data)
                self.episodes.capture(self, op, data["packet"] if op=="input" and self.source=="quest" else None)
                self.until = now+self.LEASE
        self.events.append(dict(op=op, at=round(self.wall()*1000), by=self.clients[token]["name"],
                                phase=self.phase, source=self.source, pose=self.pose.copy()))
        self.events = self.events[-512:]
        return {}

    def status(self):
        return deepcopy(dict(map=self.maps.current, versions=self.maps.list(), pose=self.pose,
                    instance=self.run_id, frame=self.revision, time=self.now()-self.started,
                    generation=self.generation, source=self.source, phase=self.phase, reason=self.reason,
                    localized=self.localized, goal=self.goal, preview=self.preview, plans=self.plan_count,
                    transient=sorted(self.obstacles), feedback="offline_kinematic", quest=self.quest.state(),
                    owner=self.clients[self.owner]["id"] if self.owner else None,
                    clients=[dict(id=c["id"], name=c["name"]) for c in self.clients.values()],
                    recording=self.episodes.status(), events=self.events[-6:]))

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.grant(None, "工作台已关闭")

    def request(self, data=None):
        with self.lock:
            if self.closed:
                return 503, {"error": "工作台已关闭"}
            self.update()
            self.revision += 1
            self.clients = {k:c for k,c in self.clients.items() if self.now()-c["seen"] < 15}
            try:
                more = self.execute(data) if data is not None else {}
                return 200, dict(self.status(), **more)
            except (ValueError, TypeError, KeyError, IndexError, OverflowError) as error:
                return 409, dict(self.status(), error=str(error) if isinstance(error, ValueError) else "参数无效")
