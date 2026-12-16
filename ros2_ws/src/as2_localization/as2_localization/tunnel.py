"""Revision-bound, bidirectional tunnel gates for isolated Nav2 missions."""
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path

from .as2 import RADIUS

OPEN = {"open", "reopened"}
STATES = OPEN | {"candidate", "blocked", "closed", "retired"}


def distance(p, a, b):
    x, y = b[0]-a[0], b[1]-a[1]
    t = max(0., min(1., ((p[0]-a[0])*x+(p[1]-a[1])*y)/(x*x+y*y or 1.)))
    return math.hypot(p[0]-a[0]-t*x, p[1]-a[1]-t*y)


class Network:
    """An edge is a short surveyed segment with one monitored cross-section."""

    def __init__(self, path, revision):
        self.path = Path(path)
        self.data = json.loads(self.path.read_text())
        self.nodes = self.data["nodes"]
        self.edges = self.data["edges"]
        if self.data["revision"] != revision or len(self.nodes)+2*len(self.edges) > 65535:
            raise ValueError("拓扑与当前地图版本不匹配或超出边编号范围")
        if not self.edges or not all(len(p) == 2 and all(map(math.isfinite, p)) for p in self.nodes):
            raise ValueError("拓扑坐标无效")
        self.gates = []
        seen = set()
        for a, b, state in self.edges:
            if not (type(a) is type(b) is int and 0 <= a < b < len(self.nodes)
                    and state in STATES and (a,b) not in seen
                    and math.dist(self.nodes[a], self.nodes[b]) > 2*RADIUS):
                raise ValueError("拓扑道路无效")
            seen.add((a,b))
            self.gates.append([(x+y)/2 for x,y in zip(self.nodes[a], self.nodes[b])])
        self.votes = [0]*len(self.edges)
        self.io = ThreadPoolExecutor(max_workers=1)
        self.write = None
        self.version = 0

    def save(self, payload):
        temp = self.path.with_suffix(".pending")
        with temp.open("w") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(self.path)
        if not hasattr(os, "O_DIRECTORY"):
            return
        fd = os.open(self.path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def close(self):
        self.io.shutdown()
        if self.write:
            self.write.result()

    def discover(self, source, xy):
        """Append one surveyed branch in this map frame. Never reuse retired IDs."""
        if (type(source) is not int or not 0 <= source < len(self.nodes) or
                len(xy) != 2 or not all(map(math.isfinite, xy)) or
                len(self.nodes)+2*len(self.edges)+3 > 65535 or
                math.dist(self.nodes[source], xy) <= 2*RADIUS):
            raise ValueError("新路坐标或编号无效")
        target = min(range(len(self.nodes)), key=lambda k: math.dist(self.nodes[k], xy))
        if math.dist(self.nodes[target], xy) > .25:
            target = len(self.nodes)
            self.nodes.append(list(xy))
        a,b = sorted((source,target))
        if (math.dist(self.nodes[a], self.nodes[b]) <= 2*RADIUS or
                any(e[:2] == [a,b] for e in self.edges)):
            raise ValueError("路段太短或已经存在")
        self.edges.append([a,b,"candidate"])
        self.gates.append([(x+y)/2 for x,y in zip(self.nodes[a], self.nodes[b])])
        self.votes.append(0)
        self.change(len(self.edges)-1, "candidate")

    def change(self, i, state):
        if state not in STATES:
            raise ValueError("无效道路状态")
        if self.edges[i][2] == "retired" and state != "candidate":
            raise ValueError("废弃路段必须重新验证")
        self.edges[i][2] = state
        self.votes[i] = 0
        self.version += 1
        self.write = self.io.submit(self.save, json.dumps(self.data))

    def observe(self, pose, rays):
        # A missing return or an occluder before the gate is not evidence of free space.
        x, y, yaw = pose
        for i, (gx, gy) in enumerate(self.gates):
            state = self.edges[i][2]
            d = math.hypot(gx-x, gy-y)
            if state in ("closed", "retired") or not .55 < d < 4.:
                self.votes[i] = 0
                continue
            j = round((math.atan2(gy-y, gx-x)-yaw+math.pi)*len(rays)/math.tau)
            values = [rays[(j+k)%len(rays)] for k in range(-2,3)]
            hit = sum(abs(r-d) < .32 for r in values) >= 3
            clear = all(d+RADIUS < r < 15. for r in values)
            n = self.votes[i]
            n = max(0,n)+1 if hit else min(0,n)-1 if clear else 0
            self.votes[i] = n
            if n >= 4 and state in OPEN:
                self.change(i, "blocked")
            elif n <= -12 and state in ("blocked", "candidate"):
                self.change(i, "open" if state == "candidate" else "reopened")

    def nearest(self, point):
        i = min(range(len(self.nodes)), key=lambda k: math.dist(self.nodes[k], point[:2]))
        if math.dist(self.nodes[i], point[:2]) > .25:
            raise ValueError("请在拓扑节点附近选择起终点")
        return i

    def graph(self):
        features = [dict(type="Feature", properties=dict(id=i, frame="map"),
                         geometry=dict(type="Point", coordinates=p)) for i,p in enumerate(self.nodes)]
        opened, closed = [], []
        for a,b,state in self.edges:
            for u,v in ((a,b),(b,a)):
                i = 65535-len(opened)-len(closed)
                (opened if state in OPEN else closed).append(i)
                features.append(dict(type="Feature", properties=dict(id=i, startid=u, endid=v),
                    geometry=dict(type="MultiLineString", coordinates=[[self.nodes[u], self.nodes[v]]])))
        return dict(type="FeatureCollection", features=features), opened, closed

    def check(self, xy):
        if not xy:
            raise ValueError("路径为空")
        for gate, edge in zip(self.gates, self.edges):
            if edge[2] not in OPEN and any(distance(gate,a,b) <= RADIUS
                    for a,b in zip(xy, xy[1:] or xy)):
                raise ValueError("路径穿过未开放路段")
