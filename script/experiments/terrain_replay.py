"""Prepare registered office frames for the offline Patchwork++ / OctoMap experiment."""
import argparse
from pathlib import Path
import struct

import numpy as np


def prepare(room, out):
    from dufomap import dufomap

    with np.load(room / "evidence.npz") as e:
        positions, rotation, offset = e["pos"], e["G"], e["offset"]
    frames = np.load(room / "frames.npy")
    ends = np.r_[0, frames[:, 1].cumsum()]
    points = np.memmap(room / "frames.bin", "<f4", "r").reshape(-1, 3)
    if (len(frames) != len(positions) or ends[-1] != len(points)
            or np.any(np.diff(ends) <= 0) or not np.isfinite(positions).all()):
        raise ValueError("Frame / pose mismatch")

    def stream():
        for i, origin in enumerate(positions):
            xyz = points[ends[i]:ends[i+1]] @ rotation + offset
            if not np.isfinite(xyz).all():
                raise ValueError(f"Non-finite frame {i}")
            yield xyz, [*origin.tolist(), 1., 0., 0., 0.]

    # Same registered world-coordinate input and parameters as the DUFOMap trial.
    model = dufomap(.05, .05, 2, num_threads=5)
    for cloud, pose in stream():
        model.run(cloud, pose, cloud_transform=False)
    model.oncePropagateCluster(if_propagate=True, if_cluster=False)
    removed = 0
    with out.open("xb") as f:
        f.write(struct.pack("<4sI", b"AS2T", len(frames)))
        for cloud, pose in stream():
            dynamic = model.segment(cloud, pose, cloud_transform=False).reshape(-1) == 1
            removed += int(dynamic.sum())
            f.write(struct.pack("<I3d", len(cloud), *pose[:3]))
            cloud.astype("<f4").tofile(f)
            dynamic.astype("u1").tofile(f)
    print(f"{len(frames)} frames, {len(points)} points, {removed} dynamic")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("room", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prepare(args.room, args.out)
