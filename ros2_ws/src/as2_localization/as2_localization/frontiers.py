"""Explore Lite candidates. Motion always belongs to the existing Mission."""
import ctypes as ct
import math
from pathlib import Path

import numpy as np

from .as2 import RADIUS, STOP_RADIUS

PLUGIN = Path(__file__).resolve().parents[4]/".cache/ros-lab/lyrical/frontiers.so"


def goals(grid, position):
    info = grid.info
    p = info.origin.position
    x,y = position[:2]
    res = info.resolution
    cells = np.ascontiguousarray(grid.data, np.int8).reshape(info.height, info.width)
    out = np.empty((64,3), np.float64)
    search = ct.CDLL(str(PLUGIN)).search
    search.argtypes = [ct.c_uint,ct.c_uint,ct.c_double,ct.c_double,ct.c_double,ct.c_void_p,
                       ct.c_double,ct.c_double,ct.c_double,ct.c_void_p,ct.c_int]
    search.restype = ct.c_int
    n = search(info.width, info.height, res, p.x, p.y, cells.ctypes.data,
               x,y,2*RADIUS,out.ctypes.data,len(out))
    if n < 0:
        raise ValueError("Explore Lite search failed")
    # The frontier itself is unknown. Approach from a footprint in known free space.
    # Approach must clear Collision Monitor's stop zone, including the cell
    # diagonal between the continuous goal and a rasterized obstacle.
    k = math.ceil(STOP_RADIUS/res + math.sqrt(2))
    yy,xx = np.ogrid[-k:k+1,-k:k+1]
    disk = xx*xx+yy*yy <= k*k
    targets = []
    for fx,fy,length in out[:n]:
        a = math.atan2(fy-y,fx-x)
        for offset in np.arange(k*res, 2., res):
            gx,gy = fx-offset*math.cos(a), fy-offset*math.sin(a)
            if math.hypot(gx-x,gy-y) < 2*RADIUS:
                break
            i,j = math.floor((gx-p.x)/res),math.floor((gy-p.y)/res)
            if not (k <= i < info.width-k and k <= j < info.height-k):
                continue
            if np.all(cells[j-k:j+k+1,i-k:i+k+1][disk] == 0):
                targets.append([float(gx),float(gy),float(a)])
                break
    return targets


class Openings:
    """Confirm pass-through rays at an old wall from distinct registered views."""
    def __init__(self, grid):
        info = grid.info
        self.res = info.resolution
        self.origin = np.array([info.origin.position.x,info.origin.position.y])
        self.cells = np.array(grid.data).reshape(info.height,info.width)
        self.views = {}
        self.confirmed = set()

    def observe(self, position, rays):
        x,y,yaw = position
        angles = np.arange(len(rays))*math.tau/len(rays)+yaw-math.pi
        steps = np.arange(RADIUS, min(8.,self.res*160),self.res)
        pos = np.array([x,y])
        pts = pos + steps[None,:,None]*np.column_stack((np.cos(angles),np.sin(angles)))[:,None,:]
        uv = np.floor((pts-self.origin)/self.res).astype(int)
        h,w = self.cells.shape
        i,j = uv[:,:,0],uv[:,:,1]
        inside = (i>=0)&(i<w)&(j>=0)&(j<h)
        hit = inside & (self.cells[j.clip(0,h-1),i.clip(0,w-1)] >= 65)
        idx = hit.argmax(axis=1)
        valid = hit.any(axis=1)&np.isfinite(rays)&(rays<15)&(rays>steps[idx]+2*RADIUS)
        # Ignore isolated returns along grazing wall edges.
        groups = valid & np.roll(valid,1) & np.roll(valid,-1)
        for beam in np.flatnonzero(groups):
            key = tuple((uv[beam,idx[beam]]//5).tolist())
            views = self.views.setdefault(key, [])
            if all(math.dist(pos, v) >= RADIUS for v in views):
                views.append(pos)
                if len(views) >= 3:
                    self.confirmed.add(key)
        return [(self.origin+(np.array(key)*5+2.5)*self.res).tolist() for key in sorted(self.confirmed)]

class Explorer:
    """One bounded search at a time. Mission owns all goal handles and user consent."""
    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.search = self.watch = self.detector = self.suspended = None
        self.candidates = []
        self.changes = []
        self.visited = []
        self.active = False

    def close(self):
        self.pool.shutdown(cancel_futures=True)

    def request(self, node):
        if (not node.has_localization() or node.phase not in ("ready", "arrived", "paused")
                or node.navigator.network or not node.stationary() or self.active
                or node.follow or (node.done and not node.done.done())):
            node.note = "探索需要定位有效、停车且无执行中的任务"
            return
        if node.phase == "paused" and node.goal:
            if not node.waypoints:
                node.note = "请先结束单点任务"
                return
            self.suspended = (node.waypoints, node.auto_yaw, node.completed,
                              node.loop_number, node.loops, node.goal)
        node.clear_task()
        node.stop("ready")
        self.active = True
        self.search = self.pool.submit(goals, node.grid, node.position())

    def cancel(self):
        if self.search:
            self.search.cancel()
        self.search = None
        self.candidates = []
        self.suspended = None
        self.active = False

    def restore(self, node):
        saved = self.suspended
        self.cancel()
        if saved:
            node.clear_task()
            (node.waypoints,node.auto_yaw,node.completed,
             node.loop_number,node.loops,node.goal) = saved
            node.stop("paused", "巡检已恢复，请确认后重新规划")

    def tick(self, node):
        if not node.has_localization():
            if self.active:
                self.restore(node)
            self.detector = None
            self.watch = None
            return
        if self.watch and self.watch.done():
            changes = self.watch.result()
            if changes != self.changes:
                from .experiment import publish_result
                self.pool.submit(publish_result, node.work, "openings.json", changes)
                if node.lio.memory:
                    node.lio.memory.refresh.set()
            self.changes = changes
            self.watch = None
        if (self.watch is None and node.lio.matched == node.lio.iteration
                and node.phase in ("ready","running","arrived")):
            if self.detector is None:
                self.detector = Openings(node.grid)
            self.watch = self.pool.submit(self.detector.observe, node.position(), node.rays.copy())
        if not self.active:
            return
        if self.search:
            if not self.search.done():
                return
            try:
                self.candidates = [p for p in self.search.result()
                    if all(math.dist(p[:2],v[:2]) > RADIUS for v in self.visited)]
            except (ValueError, OSError) as exc:
                self.restore(node)
                node.note = str(exc)
                return
            self.search = None
        if node.phase == "arrived":
            self.visited.append(node.goal)
            self.restore(node)
        elif node.phase == "ready" or (node.phase == "blocked" and node.evaluation is None):
            if not self.candidates:
                self.restore(node)
                node.note = "没有可安全到达的新边界"
                return
            node.clear_task()
            node.request_plan(self.candidates.pop(0))
        elif node.phase == "blocked":
            self.restore(node)
