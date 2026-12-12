"""Versioned local scenes. Coordinates are grid indices with bottom-left origin."""
from copy import deepcopy
import heapq
import json
import math
from pathlib import Path
import uuid


def number(x, low, high):
    if type(x) not in (int, float) or not low <= x <= high:
        raise ValueError("参数超出范围")
    return x


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 32 or not value.isprintable():
        raise ValueError("请输入 1–32 个可见字符")
    return value.strip()


def point(m, xy):
    if (not isinstance(xy, (tuple, list)) or len(xy) != 2 or
            any(type(v) is not int or not 0 <= v < limit
                for v, limit in zip(xy, [m["width"], m["height"]]))):
        raise ValueError("请在地图范围内选择位置")
    return tuple(xy)


def cells(rect):
    x, y, u, v = rect
    for i in range(x, u+1):
        for j in range(y, v+1):
            yield i, j


def example(name="测试实验室"):
    return dict(scene=label(name), version=1, id=uuid.uuid4().hex, source="synthetic",
                width=48, height=32, resolution=.2, start=[5, 6], yaw=0,
                walls=[[10, 1, 11, 15], [10, 21, 11, 30], [22, 14, 29, 18],
                       [33, 9, 34, 29], [39, 23, 45, 26], [15, 6, 21, 7]],
                goals={"实验台前": [41, 20, 90], "入口": [5, 6, 0]},
                zones=[dict(kind="slow", box=[27, 3, 38, 7], speed=.25),
                       dict(kind="blocked", box=[17, 21, 21, 25])])


class Grid:
    def __init__(self, m, transient=()):
        self.map = m
        w, h = m["width"], m["height"]
        self.free = {(x, y) for x in range(1, w-1) for y in range(1, h-1)}
        self.limits = {}
        obstacles = set(transient)
        for box in m["walls"]:
            obstacles.update(cells(box))
        for zone in m["zones"]:
            if zone["kind"] == "blocked":
                obstacles.update(cells(zone["box"]))
            else:
                for p in cells(zone["box"]):
                    self.limits[p] = min(zone["speed"], self.limits.get(p, 1.))
        # One cell of clearance in the synthetic test model, not a measured footprint.
        for x, y in obstacles:
            for i in range(x-1, x+2):
                for j in range(y-1, y+2):
                    self.free.discard((i, j))

    def speed(self, p):
        return self.limits.get(p, 1.)

    def edge(self, a, b):
        return (a in self.free and b in self.free and (a[0], b[1]) in self.free
                and (b[0], a[1]) in self.free and math.dist(a, b) <= math.sqrt(2))

    def plan(self, start, goal):
        start, goal = point(self.map, start), point(self.map, goal)
        if start not in self.free or goal not in self.free:
            raise ValueError("起点或终点落在障碍、边界或禁行缓冲区")
        queue = [(0., 0., start)]
        costs, prior = {start: 0.}, {}
        while queue:
            _, cost, p = heapq.heappop(queue)
            if costs[p] < cost:
                continue
            if p == goal:
                path = [goal]
                while path[-1] != start:
                    path.append(prior[path[-1]])
                path.reverse()
                length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
                return dict(points=path, length_m=round(length*self.map["resolution"], 3),
                            planner="offline_astar", version_id=self.map["id"])
            x, y = p
            for q in cells([x-1, y-1, x+1, y+1]):
                if p == q or not self.edge(p, q):
                    continue
                alt = cost + math.dist(p, q) / min(self.speed(p), self.speed(q))
                if alt < costs.get(q, math.inf):
                    costs[q], prior[q] = alt, p
                    heapq.heappush(queue, (alt+math.dist(q, goal), alt, q))
        raise ValueError("没有可通行的路径")


class Scenes:
    def __init__(self, file):
        self.file = Path(file)
        if self.file.exists():
            doc = json.loads(self.file.read_text(encoding="utf8"))
            self.versions, self.active = doc["versions"], doc["active"]
            self.select(self.active)
        else:
            default = example()
            self.versions, self.active = [default], default["id"]

    @property
    def current(self):
        return next(m for m in self.versions if m["id"] == self.active)

    def list(self):
        return [{k: m[k] for k in ("scene", "id", "version")} for m in self.versions]

    def _save(self, active, versions):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix("." + uuid.uuid4().hex + ".tmp")
        with tmp.open("x", encoding="utf8") as stream:
            json.dump(dict(active=active, versions=versions), stream, ensure_ascii=False, allow_nan=False)
        tmp.replace(self.file)
        self.active, self.versions = active, versions

    def select(self, active):
        if not any(m["id"] == active for m in self.versions):
            raise ValueError("地图版本不存在")
        if active != self.active:
            self._save(active, self.versions)

    def edit(self, expected, op, data):
        if self.active != expected:
            raise ValueError("地图已更新，请重新选择")
        if op == "select":
            return self.select(data["id"])
        m = deepcopy(self.current)
        if op == "new":
            m = example(data["name"])
            if any(v["scene"] == m["scene"] for v in self.versions):
                raise ValueError("场景名称已存在")
        else:
            m["id"] = uuid.uuid4().hex
            m["version"] = 1 + max(v["version"] for v in self.versions if v["scene"] == m["scene"])
            if op == "goal":
                x, y = point(m, data["point"])
                m["goals"][label(data["name"])] = [x, y, number(data["yaw"], -180, 180)]
            elif op == "remove_goal":
                del m["goals"][label(data["name"])]
            elif op == "zone":
                x, y = point(m, data["a"])
                u, v = point(m, data["b"])
                box = [min(x, u), min(y, v), max(x, u), max(y, v)]
                zone = dict(box=box, kind=data["kind"])
                if zone["kind"] == "slow":
                    zone["speed"] = number(data["speed"], .05, 1)
                elif zone["kind"] != "blocked":
                    raise ValueError("未知区域类型")
                m["zones"].append(zone)
            elif op == "remove_zone":
                i = data["index"]
                if type(i) is not int or not 0 <= i < len(m["zones"]):
                    raise ValueError("未知区域")
                m["zones"].pop(i)
            else:
                raise ValueError("未知地图操作")
        if len(m["goals"]) > 64 or len(m["zones"]) > 32:
            raise ValueError("当前场景已满")
        grid = Grid(m)
        if any(tuple(xy[:2]) not in grid.free for xy in [m["start"], *m["goals"].values()]):
            raise ValueError("目标或起点与障碍、边界或禁行区冲突")
        self._save(m["id"], self.versions+[m])
