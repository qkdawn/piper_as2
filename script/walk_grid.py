"""Conservative floor-evidence occupancy grid. The origin is the lower left pixel corner."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

RES = 0.05
OCCUPIED, UNKNOWN, FREE = 0, 127, 254


def votes(scans, resolution, positions):
    points = np.vstack(scans)
    if not np.isfinite(points).all() or resolution <= 0:
        raise ValueError("invalid observations")
    lower, upper = np.percentile(points[:, :2], [0.05, 99.95], axis=0)
    origin = np.floor(lower / resolution).astype(int) - 6
    width, height = np.ceil(upper / resolution).astype(int) - origin + 6
    if min(width, height) < 1 or width * height > 5000000:
        raise ValueError("invalid grid extent")
    ground, obstacle, uncertain = np.zeros((3, height, width), dtype=np.int32)
    heights = np.zeros((23, height, width), dtype=np.int32)
    if len(scans) != len(positions):
        raise ValueError("scan count mismatch")
    for scan, pos in zip(scans, positions):
        x, y = (np.floor(scan[:, :2] / resolution).astype(int) - origin).T
        z = scan[:, 2]
        inside = (x >= 0) & (y >= 0) & (x < width) & (y < height)
        # Near-body low returns may be leg/self hits. Require an independent view.
        near = (np.linalg.norm(scan[:, :2] - pos, axis=1) < 0.70) & (z < 0.25)
        above = inside & (z >= 0.10) & (z <= 1.20) & ~near
        band = np.floor((z[above] - 0.10) / 0.05).astype(int)
        heights.flat[np.unique((band * height + y[above]) * width + x[above])] += 1
        for layer, mask in [
            (ground, abs(z) <= 0.055),
            (uncertain, ((z > 0.055) & ((z < 0.10) | near)) | (z < -0.08)),
        ]:
            hit = inside & mask
            # A dense return in one scan cannot create multiple independent votes.
            layer.flat[np.unique(y[hit] * width + x[hit])] += 1
    obstacle = heights.max(axis=0)
    return origin * resolution, ground, obstacle, uncertain


def classify(ground, obstacle, uncertain):
    cells = np.full(ground.shape, UNKNOWN, dtype=np.uint8)
    blocked = obstacle >= 3
    clear = (
        (ground >= 3)
        & ((obstacle == 0) | ((obstacle == 1) & (ground >= 10)))
        & (uncertain < np.maximum(3, ground))
    )
    cells[clear] = FREE
    cells[blocked] = OCCUPIED
    return cells


def write_grid(folder):
    with np.load(folder / "observations.npz") as data:
        scans = np.split(data["points"], np.cumsum(data["counts"])[:-1])
    meta = json.loads((folder / "trajectory.json").read_text())
    xy = np.array([row["map_T_sensor"] for row in meta["poses"][: meta["map_scans"]]])[:, :2, 3]
    origin, g, o, u = votes(scans, RES, xy)
    grid = classify(g, o, u)
    h, w = grid.shape
    x, y = np.floor((xy - origin) / RES).astype(int).T
    if min(x) < 0 or min(y) < 0 or max(x) >= w or max(y) >= h:
        raise ValueError("trajectory outside grid")
    labels, n = ndimage.label(grid == FREE)
    sizes = np.bincount(labels.ravel())[1:]

    def counts(a):
        return {
            name: int((a == value).sum())
            for name, value in [("occupied", OCCUPIED), ("unknown", UNKNOWN), ("free", FREE)]
        }

    stats = dict(
        width=w,
        height=h,
        resolution=RES,
        origin=origin.tolist(),
        cells=counts(grid),
        path_cells=counts(grid[y, x]),
        components=n,
        largest_free=int(sizes.max(initial=0)),
        floor_tolerance_m=0.055,
        obstacle_band_m=[0.10, 1.20],
        min_scans=3,
    )
    raw = f"P5\n{w} {h}\n255\n".encode() + grid[::-1].tobytes()
    (folder / "map.pgm").write_bytes(raw)
    (folder / "map.yaml").write_text(
        f"""image: map.pgm
mode: trinary
resolution: {RES}
origin: [{origin[0]:.4f}, {origin[1]:.4f}, 0.0]
negate: 0
occupied_thresh: 0.65
free_thresh: 0.25
""",
        encoding="ascii",
    )
    (folder / "grid.json").write_text(json.dumps(stats, indent=2))
    colors = np.zeros((256, 3), np.uint8)
    colors[[OCCUPIED, UNKNOWN, FREE]] = [[28, 47, 61], [182, 198, 207], [248, 249, 245]]
    Image.fromarray(colors[grid[::-1]]).resize((w * 5, h * 5), Image.Resampling.NEAREST).save(
        folder / "grid.png"
    )
    print(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    write_grid(parser.parse_args().folder)
