"""Paired ablation on the same frozen map. No body transform or odometry correction."""
import argparse
import hashlib
import json
from pathlib import Path

from relocalize_walk import (Reader, messages, scan_layout, timestamps, cloud_xyz, CLOUD_TOPIC,
                             voxel, register, cold_seed, cKDTree, np, read_map)
from sensors.local_map import transform
from walk_extrinsics import floor_observation


def compare(tree, points, seeds, check):
    results = {}
    for key, seed in seeds.items():
        try:
            pose, rmse, overlap = register(points, tree, seed, iterations=100)
        except ValueError as exc:
            results[key] = dict(error=str(exc))
            continue
        distances = tree.query(transform(check, pose))[0]
        results[key] = dict(xy=pose[:2, 3].tolist(), rmse=rmse, overlap=overlap,
                            check_median=float(np.median(distances)), pose=pose.tolist())
    return results


def paired(rows, a, b):
    delta = [np.array(row[a]["xy"])-row[b]["xy"] for row in rows
             if "xy" in row[a] and "xy" in row[b]]
    if not delta:
        return dict(count=0)
    return dict(count=len(delta), median_xy=np.median(delta, axis=0).tolist(),
                median_distance=float(np.median(np.linalg.norm(delta, axis=1))))


def run(bag, folder):
    grid = read_map(folder)
    meta = json.loads((folder/"trajectory.json").read_bytes())
    raw = (folder/"map.ply").read_bytes()
    old = json.loads((folder/"relocalization.json").read_bytes())
    if (hashlib.sha256(raw).hexdigest() != meta["map_sha256"] or old["grid"] != grid["version"]
            or old["reference"] != meta["map_sha256"]):
        raise ValueError("map mismatch")
    model = np.frombuffer(raw.split(b"end_header\n", 1)[1], "<f4").reshape(-1, 3)
    tree = cKDTree(model)
    seed = np.array(meta["poses"][meta["map_scans"]-1]["map_T_sensor"])
    tail = [p for p in meta["poses"] if p["stage"] == "localize"]
    scores = {int(m["stamp_ns"]): m for m in old["matches"]}
    scans, imu, frames = [], [], {}
    with Reader(bag) as reader:
        for topic, _, _, msg in messages(reader):
            if not msg.header.frame_id or frames.setdefault(topic, msg.header.frame_id) != msg.header.frame_id:
                raise ValueError("frame changed")
            if topic == CLOUD_TOPIC:
                scan_layout(msg)
                t = round(float(timestamps(msg).max())*1e9)
                if t >= tail[0]["stamp_ns"]:
                    scans.append((t, msg))
            else:
                t = msg.header.stamp.sec*10**9+msg.header.stamp.nanosec
                a = msg.linear_acceleration
                if t > meta["poses"][meta["map_scans"]-1]["stamp_ns"]:
                    imu.append([t, a.x, a.y, a.z])
    if [t for t, _ in scans] != [m["stamp_ns"] for m in tail]:
        raise ValueError("wrong scan timeline")
    imu = np.array(imu)
    if set(frames.values()) != {"hesai_lidar"} or len(imu) < 100:
        raise ValueError("missing IMU or wrong frame")
    rows = []
    for idx, (t, msg) in enumerate(scans):
        if t not in scores:
            continue
        batch = scans[max(idx-5, 0):idx+6]
        w = imu[(imu[:, 0] >= batch[0][0]-3e8) & (imu[:, 0] <= batch[-1][0])]
        single = cloud_xyz(msg, 12000)
        combined = np.vstack([cloud_xyz(m, 50000) for _, m in batch])
        ranges = np.linalg.norm(combined, axis=1)
        check = voxel(combined[(ranges >= .25) & (ranges < .5)], .025)
        floor = floor_observation(voxel(combined, .03), w[:, 1:4].mean(0))
        single = voxel(single[np.linalg.norm(single, axis=1) > .5], .06)
        merged = voxel(combined[ranges > .5], .06)
        cold, _, _ = cold_seed(model, tree, merged, w[:, 1:4].mean(0))
        seeds = dict(last=seed, cold=cold)
        row = dict(stamp_ns=str(t), floor=floor, near_fraction=float(np.mean(ranges<.5)))
        for name, points in [("single", single), ("batch", merged)]:
            for key, result in compare(tree, points, seeds, check).items():
                row[name+"_"+key] = result
        if not np.allclose(row["batch_cold"]["xy"], scores[t]["xy"], atol=1e-5):
            raise ValueError("cold start mismatch")
        row["logged"] = dict(xy=np.array(tail[idx]["map_T_sensor"])[:2, 3].tolist())
        rows.append(row)
        print(idx, flush=True)
    report = dict(grid=grid["version"], reference=old["reference"], confirmed=False,
                  original_gap=old["disagreement_m"], rows=rows,
                  seed_batch=paired(rows,"batch_cold","batch_last"),
                  seed_single=paired(rows,"single_cold","single_last"),
                  input_last=paired(rows,"batch_last","single_last"),
                  input_cold=paired(rows,"batch_cold","single_cold"),
                  paired_gap=paired(rows,"batch_cold","logged"))
    for mode in ["batch_cold","batch_last","single_last","single_cold"]:
        good = [row[mode] for row in rows if "xy" in row[mode]]
        if good:
            report[mode] = dict(count=len(good), **{k:np.median([v[k] for v in good],axis=0).tolist()
                                      for k in ("rmse","check_median","xy")})
    if len(rows) != len(scores) or len(rows) < 9:
        raise ValueError("incomplete paired comparison")
    planes = [row["floor"] for row in rows]
    report["extrinsics"] = dict(sensor_frame="hesai_lidar", base_T_lidar=None,
        reason="no independent base_link reference", topics=frames,
        median_floor_height_m=float(np.median([v["height_m"] for v in planes])),
        median_gravity_difference_deg=float(np.median([v["gravity_difference_deg"] for v in planes])),
        median_up=np.median([v["up"] for v in planes], axis=0).tolist())
    report["restart_flags"] = sum((v["restart_shift_m"] or 0) > grid["resolution"] for v in scores.values())
    report["replication"] = paired(rows,"single_last","logged")
    report["near_fraction"] = float(np.median([r["near_fraction"] for r in rows]))
    (folder/"seed-audit.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    print({k:v for k,v in report.items() if k!="rows"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bag", type=Path)
    parser.add_argument("folder", type=Path)
    run(**vars(parser.parse_args()))
