"""Reconstruct a historical walk from registered NPY frames in camera_init."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

from refine_walk import fuse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lio_export import export, trajectory


def assemble(source, output, up=None, until_ns=None):
    data = json.loads((source / "poses.json").read_bytes())
    frames = set(data["registered"])
    matched = [row for row in data["poses"] if row[0] in frames
               and (until_ns is None or row[0] <= until_ns)]
    if len(matched) < 10:
        raise ValueError("insufficient matched output")
    basis, poses = trajectory({"poses": matched}, up)

    def registered():
        for row in poses:
            stamp = int(row["stamp_ns"])
            points = np.load(source / f"{stamp}.npy", allow_pickle=False)
            if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
                raise ValueError("invalid points")
            # Registered scans are already in camera_init. Only apply gravity alignment.
            points = points @ basis.T
            position = np.asarray(row["map_T_sensor"])[:3, 3]
            yield points[np.linalg.norm(points - position, axis=1) < 20]

    model = fuse(registered(), 0.05)
    if not len(model):
        raise ValueError("no repeated voxels")
    export(output, basis, poses, model, up=up, scans=len(poses),
           source_poses=len(data["poses"]), until_ns=until_ns)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--up", nargs=3, type=float)
    parser.add_argument("--until-ns", type=int, help="last trusted device time, inclusive")
    assemble(**vars(parser.parse_args()))
