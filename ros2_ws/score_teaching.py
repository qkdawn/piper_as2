"""Independent post-processing of teach_bench logs. No ROS or simulation imports."""
import base64
import json
import math
from pathlib import Path
import sys

import numpy as np


def read(path):
    return json.loads(path.read_text())


def grid_coverage(grid, route):
    """Score the exported 2D map at all recorded keyframes, including stops."""
    x, y, yaw = grid["origin"]
    c, s = math.cos(yaw), math.sin(yaw)
    points = np.array(route["samples"])[route["keys"], 1:3]
    pixels = np.frombuffer(base64.b64decode(grid["pixels"]), np.uint8)
    raster = pixels.reshape(grid["height"], grid["width"])[::-1]
    i, j = np.floor((points-[x, y]) @ [[c, -s], [s, c]] / grid["resolution"]).astype(int).T
    inside = (i >= 0) & (j >= 0) & (i < grid["width"]) & (j < grid["height"])
    values = raster[j[inside], i[inside]]
    return dict(outside=int((~inside).sum()), free=int((values == 254).sum()),
                unknown=int((values == 205).sum()), occupied=int((values == 0).sum()))


def score(folder, task):
    trace = read(folder/f"{task}.json")
    samples = np.load(folder/f"{task}.npy").reshape(-1, 22)
    teach = read(folder/"teach.json")
    truth = np.array([t["truth"] for t in trace])
    result = dict(scene=folder.name, task=task, phase=trace[-1]["phase"],
                  contacts=trace[-1]["contacts"], frames=len(trace),
                  heightChangeM=float(samples[-1, 2]-samples[0, 2]),
                  maxTiltDeg=float(np.rad2deg(np.abs(samples[:, 3:5])).max()),
                  phases=list(dict.fromkeys(t["phase"] for t in trace)), reason=trace[-1]["note"])
    if trace[-1]["phase"] == "failed":
        return result
    # 20 independent 5 ms scoring samples per mission tick. Localization
    # starts reporting after initialization, so trace offsets are not ticks.
    measured = [row for row in trace if row.get("lioZ") is not None]
    if measured:
        indices = np.array([row["frame"] for row in measured])*20-1
        if indices.min() < 0 or indices.max() >= len(samples):
            raise ValueError("Missing scoring samples for height comparison")
        z = samples[indices, 2]
        estimate_z = np.array([row["lioZ"] for row in measured])
        error_cm = 100*((estimate_z-estimate_z[0])-(z-z[0]))
        result.update(heightFrames=len(z), lioRiseM=float(estimate_z[-1]-estimate_z[0]),
                      heightRmsCm=float(np.sqrt(np.mean(error_cm**2))),
                      heightEndErrorCm=float(error_cm[-1]))
    if task == "teach":
        if not (folder/"route.json").exists():
            result.update(phase="incomplete", reason="No saved route", contacts=None)
            return result
        route = read(folder/"route.json")
        result.update(keys=len(route["keys"]), zRangeM=np.ptp(np.array(route["samples"])[:, 3]))
        if (folder/"grid.json").is_file():
            result["gridKeys"] = grid_coverage(read(folder/"grid.json"), route)
        # Independent wall surface distances, for the empty room only.
        if folder.name == "flat":
            content = (folder/"fastlio.pcd").read_bytes().split(b"DATA binary\n", 1)[1]
            x, y, z = np.frombuffer(content, "<f4").reshape(-1, 3).T
            residual = np.min(np.abs([x+1.5, x-6.5, y+1.5, y-1.8]), axis=0)
            wall = residual[z > .15]
            if len(wall):
                result.update(wallPoints=len(wall), wallP95cm=float(np.percentile(wall, 95)*100))
        return result
    active = [i for i, r in enumerate(trace) if r["phase"]=="running"]
    result["localized"] = any(t["localized"] for t in trace)
    if not active:
        return result
    goal = np.array(teach[0 if task == "loops" else -1]["truth"])
    teach_samples = np.load(folder/"teach.npy").reshape(-1, 22)
    goal_z = teach_samples[0 if task == "loops" else -1, 2]
    result.update(endHeightErrorCm=float(100*(samples[-1, 2]-goal_z)),
                  end3DCm=float(100*np.hypot(np.linalg.norm(truth[-1, :2]-goal[:2]),
                                            samples[-1, 2]-goal_z)))
    if task == "loss":
        lost = [i for i, r in enumerate(trace) if r["phase"] == "blocked" and not r["localized"]]
        result["lossDetected"] = bool(lost)
        if lost:
            i = lost[0]
            j = next((k for k in range(i+1, len(trace)) if trace[k]["localized"]), len(trace))
            result.update(lossReason=trace[i]["note"], lossFrame=trace[i]["frame"],
                          nonzeroWhileLost=sum(any(t["cmd"]) for t in trace[i:j]),
                          staleFitWhileLost=sum(t.get("registration") is not None for t in trace[i:j]),
                          driftAfterLossCm=100*np.linalg.norm(truth[i:j,:2]-truth[i,:2], axis=1).max(),
                          recovered=any(t["localized"] and t["phase"]=="running" for t in trace[j:]))
    if task in ("static", "closed", "crossing"):
        # A conservative circular body envelope around the independently
        # measured centre, relative to the commanded mocap box positions.
        elapsed = np.array([t["frame"] for t in trace])-next(t["frame"] for t in trace if t["phase"]=="ready")
        visible = elapsed > 0
        y = np.zeros(len(trace))
        if task == "crossing":
            visible &= (elapsed >= 19) & (elapsed <= 65)
            y = (elapsed-41)*.055
        if task == "closed" and "blocked" in result["phases"]:
            visible &= elapsed <= next(e for e,t in zip(elapsed, trace) if t["phase"]=="blocked")+15
        delta = np.abs(truth[:, :2]-np.column_stack((np.full(len(trace),2.25), y)))
        if visible.any():
            result["boxMarginCm"] = 100*(np.linalg.norm(np.maximum(delta[visible]-.34, 0.), axis=1).min()-.467)
            result["maxLateralM"] = abs(truth[:,1]).max()
    ref = np.array([t["truth"][:2] for t in teach])
    # Nearest recorded sample is an upper bound on lateral error, not along-track timing.
    distances = np.linalg.norm(truth[active, None, :2]-ref[None, :, :], axis=2).min(axis=1)
    estimate = np.array([trace[i]["pose"] for i in active])
    dt = np.diff([t["wall"] for t in trace])
    dt = dt[np.array([a["phase"]==b["phase"]=="running" for a,b in zip(trace,trace[1:])])]
    if len(dt):
        result.update(reportHz=1/dt.mean(), reportOver120=int((dt>.12).sum()))
    result.update(routeRmsCm=100*np.sqrt(np.mean(distances**2)),
                  localizationRmsCm=100*np.sqrt(np.mean(np.sum((estimate[:, :2]-truth[active,:2])**2, axis=1))),
                  endCm=100*math.dist(truth[-1, :2], goal[:2]),
                  endDeg=abs(math.degrees(math.remainder(truth[-1, 2]-goal[2], math.tau))),
                  replans=trace[-1]["replans"], loop=trace[-1]["loop"])
    return result


if __name__ == "__main__":
    root = Path(sys.argv[1])
    for path in sorted(root.glob("*/*.npy")):
        if path.stem=="teach" or (path.parent/"route.json").exists():
            print(json.dumps(score(path.parent, path.stem), ensure_ascii=False))
