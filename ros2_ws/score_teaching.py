"""Independent post-processing of teach_bench logs. No ROS or simulation imports."""
import json
import math
from pathlib import Path
import sys

import numpy as np


def read(path):
    return json.loads(path.read_text())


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
    if task == "teach":
        if not (folder/"route.json").exists():
            result.update(phase="incomplete", reason="No saved route", contacts=None)
            return result
        route = read(folder/"route.json")
        result.update(keys=len(route["keys"]), zRangeM=np.ptp(np.array(route["samples"])[:, 3]))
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
