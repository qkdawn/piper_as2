"""Bounded cross-track refinement on Nav2's published global occupancy grid."""
import numpy as np


def center_path(xy, costs, origin, resolution):
    path = np.asarray(xy, dtype=float)
    if (path.ndim != 2 or path.shape[1] != 2 or not np.isfinite(path).all()
            or not np.isfinite(resolution) or resolution <= 0 or not np.isfinite(origin).all()
            or costs.ndim != 2 or not costs.size):
        raise ValueError("invalid path or global costmap")
    if len(path) < 3:
        return path
    uv = (path-origin)/resolution
    tangent = uv[2:]-uv[:-2]
    length = np.linalg.norm(tangent, axis=1)
    normal = tangent[:, ::-1]*[-1., 1.]/np.maximum(length[:, None], 1e-6)
    # Look across the path, never along it. A 253/254 raw cost is 99/100
    # in Nav2 OccupancyGrid. Unknown cells cannot form a traversable band.
    offset = np.arange(-40, 41)/10
    cell = np.floor(uv[1:-1, None, :] + normal[:, None, :]*offset[None, :, None]).astype(int)
    x, y = cell.transpose(2, 0, 1)
    h, w = costs.shape
    inside = (x>=0) & (x<w) & (y>=0) & (y<h)
    c = costs[y.clip(0, h-1), x.clip(0, w-1)]
    valid = inside & (c >= 0) & (c < 99)
    # Only a single bounded gap between inflated edges can be centered.
    lo = valid.argmax(axis=1)
    hi = len(offset)-1-valid[:, ::-1].argmax(axis=1)
    rows = np.arange(len(lo))
    # Never cross an unknown or occupied cell to reach a different gap.
    walls = inside & (c == 99)
    candidate = ((length > .01) & (lo > 0) & (hi < len(offset)-1)
                 & walls[rows, lo-1] & walls[rows, (hi+1).clip(max=len(offset)-1)]
                 & (valid[:, 40] | walls[:, 40])
                 & (valid.sum(axis=1) == hi-lo+1) & (hi-lo < 60))
    middle = (offset[lo]+offset[hi])/2
    # A one-cell opening can alternate sides when the scan layer updates.
    # Move at most 1.5 cells, and only across inflation, never an actual hit.
    delta = np.clip(middle, -1.5, 1.5)
    move = candidate & (delta >= offset[lo]) & (delta <= offset[hi])
    traversed = (offset >= np.minimum(0., delta[:, None])) & (offset <= np.maximum(0., delta[:, None]))
    move &= ~(traversed & ~(valid | walls)).any(axis=1)
    out = path.copy()
    out[1:-1] += normal*np.where(move, delta, 0.)[:, None]*resolution
    return out


class BlockedPath(ValueError):
    """A valid grid is available, but it does not admit this path."""


async def check_start(path, node, diagnostics):
    """Recheck a rejected initial path once after a fresh costmap publication."""
    grid = node.global_grid
    try:
        return refine(path, grid, check=True)
    except BlockedPath:
        # The global costmap updates at 8 Hz but publishes at 3 Hz.
        # Never wait during active tracking. No FollowPath has started yet.
        start = node.iteration
        for _ in range(5):
            await node.next_clock()
            if node.phase not in ("running", "starting"):
                raise
            current = node.global_grid
            if current is not None and current is not grid:
                old, new = grid.header.stamp, current.header.stamp
                if (new.sec, new.nanosec) > (old.sec, old.nanosec):
                    if diagnostics is not None:
                        diagnostics.append(dict(tick=start, rechecked=node.iteration,
                                                previous=[old.sec, old.nanosec],
                                                updated=[new.sec, new.nanosec]))
                    return refine(path, current, check=True)
        raise


def refine(path, grid, *, check=False):
    if grid is None or path.header.frame_id != "map" or grid.header.frame_id != "map":
        raise ValueError("missing global costmap or wrong frame")
    info = grid.info
    p = info.origin.position
    costs = np.frombuffer(grid.data, dtype=np.int8).reshape(info.height, info.width)
    poses = [s.pose.position for s in path.poses]
    result = center_path([(s.x, s.y) for s in poses], costs, [p.x, p.y], info.resolution)
    if check:
        # The BT additionally validates the whole path on the live Nav2
        # costmap, including any changes since this published snapshot.
        x, y = np.floor((result-[p.x, p.y])/info.resolution).astype(int).T
        if ((x < 0).any() or (x >= info.width).any() or (y < 0).any() or (y >= info.height).any()
                or (costs[y, x] < 0).any() or (costs[y, x] >= 99).any()):
            raise BlockedPath("path intersects a blocked or unknown costmap cell")
    for s, (x, y) in zip(poses, result):
        s.x, s.y = float(x), float(y)
    return result.tolist()
