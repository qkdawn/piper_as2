"""Build a local reference from early scans and localize later scans against the frozen map."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from rosbags.rosbag2 import Reader

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from perception.lidar.cloud import cloud_xyz
from mapping.registration.lio import CLOUD_TOPIC, aligned_window, inspect, messages, Timeline
from mapping.registration.local_map import build, encode_map, read_reference_map, voxel


def scans(reader, window):
    index = 0
    for topic, _, _, msg in messages(reader):
        if topic != CLOUD_TOPIC:
            continue
        index += 1
        if window["first"] <= index <= window["last"]:
            xyz = cloud_xyz(msg, msg.width * msg.height)
            radius = np.linalg.norm(xyz, axis=1)
            stamp = msg.header.stamp
            yield stamp.sec*10**9 + stamp.nanosec, voxel(xyz[(radius > .35) & (radius < 15)])


def read_map(path, frames):
    meta = json.loads((path / "trajectory.json").read_text())
    if meta["source_frames"] != frames or meta["method"] != "local_3d_icp":
        raise ValueError("incompatible reference frame")
    return read_reference_map(path, meta)


def run(folder, output, train, reference=None):
    if output.exists() or folder.resolve() in output.resolve().parents:
        raise ValueError("use a new output directory outside the input bag")
    with Reader(folder) as reader:
        timing = Timeline()
        source = inspect(reader, timing)
        window = aligned_window(timing.report())
        fixed = None
        if reference is not None:
            fixed = read_map(reference, source["frames"])
            train = 0
        model, poses = build(scans(reader, window), train, fixed)
    held = poses[train:]
    stats = dict(frame="reference_first_lidar", method="local_3d_icp", imu_use="coverage_only",
                 calibrated=False, window=window, source_frames=source["frames"],
                 map_scans=train, map_points=len(model), localized=len(held),
                 median_residual_m=float(np.median([p["rmse_m"] for p in held])),
                 min_overlap=min(p["overlap"] for p in held))
    output.mkdir()
    data = encode_map(model)
    stats["map_sha256"] = hashlib.sha256(data).hexdigest()
    (output / "map.ply").write_bytes(data)
    (output / "trajectory.json").write_text(json.dumps(dict(**stats, poses=poses), indent=2))
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--train", type=int, default=12)
    parser.add_argument("--reference", type=Path, help="freeze a previous map; start near its origin")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.folder, args.output, args.train, args.reference), indent=2))
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
