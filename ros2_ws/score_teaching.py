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


def distribution(values):
    a = np.asarray(values, dtype=float)
    if not len(a):
        return {"count": 0}
    return dict(count=len(a), meanMs=float(a.mean()), p95Ms=float(np.percentile(a, 95)),
                p99Ms=float(np.percentile(a, 99)), maxMs=float(a.max()))


def control_stats(trace, data):
    # Match by ROS stamp, not callback tick. A callback can be dispatched
    # one spin later. Count missing ticks and keep the resulting long gaps.
    segments = {}
    running = False
    segment = 0
    for row in trace:
        active = row["phase"] == "running"
        if active:
            if not running:
                segment += 1
            segments[row["stamp"]] = segment
        running = active
    commands = [c for c in data["commands"] if c["stamp"] in segments]
    unique = {c["stamp"] for c in commands}
    result = dict(expected=len(segments), received=len(commands), missing=len(segments)-len(unique),
                  duplicates=len(commands)-len(unique), planning=distribution(data["planningMs"]))
    retries = [row for row in trace if row.get("retrying") and row["phase"] == "running"]
    if retries:
        stamps = {row["stamp"] for row in retries}
        messages = [c for c in commands if c["stamp"] in stamps]
        result.update(retryFrames=len(stamps), retryOutputs=len(messages),
                      retryNonzero=sum(any(c["twist"]) for c in messages),
                      retryDriveNonzero=sum(any(r["cmd"]) for r in retries))
    for key in ("source", "dispatch"):
        intervals = [(b[key]-a[key])/1e6 for a,b in zip(commands,commands[1:])
                     if segments[a["stamp"]] == segments[b["stamp"]]]
        stats = distribution(intervals)
        if intervals and min(intervals) > 0:
            stats.update(hz=1000/stats["meanMs"], over120=sum(d > 120 for d in intervals))
        result[key] = stats
    return result


def stop_stats(trace, samples, data):
    stops = []
    for i,row in enumerate(trace):
        if row["phase"] != "blocked" or (i and trace[i-1]["phase"] == "blocked"):
            continue
        j = next((n for n in range(i+1,len(trace)) if trace[n]["phase"] != "blocked"),len(trace))
        stamps = {t["stamp"] for t in trace[i:j]}
        outputs = [c for c in data["commands"] if c["stamp"] in stamps]
        start, end = row["frame"]*20-1, trace[j-1]["frame"]*20
        xy = samples[start:end,:2]
        entry = dict(frame=row["frame"], reason=row["note"], blockedTicks=j-i,
                     zeroAtStop=any(c["stamp"] == row["stamp"] and not any(c["twist"]) for c in outputs),
                     nonzero=sum(any(c["twist"]) for c in outputs),
                     maxDisplacementCm=float(100*np.linalg.norm(xy-xy[0], axis=1).max()),
                     finalSpeedMps=trace[j-1]["speed"])
        fault = next((r for r in trace[:i] if r.get("disconnect")), None)
        if fault:
            fault_xy = samples[fault["frame"]*20-1:end,:2]
            retry = next((r for r in trace[:i] if r.get("retrying") and r["frame"] > fault["frame"]), None)
            if retry:
                brake = samples[retry["frame"]*20-1:end,:2]
                entry.update(retryTicks=retry["frame"]-fault["frame"],
                             fromRetryCm=float(100*np.linalg.norm(brake-brake[0], axis=1).max()))
            entry.update(speedAtFaultMps=fault["speed"],
                         fromFaultCm=float(100*np.linalg.norm(fault_xy-fault_xy[0], axis=1).max()),
                         detectionTicks=row["frame"]-fault["frame"],
                         detectionWallMs=1000*(row["wall"]-fault["wall"]))
        stops.append(entry)
    return stops


def initial_registration(trace):
    """Score the first ready pose before any route command is submitted."""
    ready = next((r for r in trace if r["phase"] == "ready" and r["localized"]), None)
    if ready is None:
        return {}
    return dict(initialSource=ready.get("origin"), readySeconds=ready.get("sinceLaunch"),
                initialErrorCm=100*math.dist(ready["pose"][:2], ready["truth"][:2]),
                initialYawDeg=abs(math.degrees(math.remainder(ready["pose"][2]-ready["truth"][2], math.tau))),
                initialSearch=(ready.get("registration") or {}).get("search"))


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
    control = folder/f"{task}.control.json"
    if control.exists() and trace[-1]["phase"] != "failed":
        data = read(control)
        result.update(control=control_stats(trace, data), stops=stop_stats(trace, samples, data))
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
    result.update(initial_registration(trace))
    if task == "alternate":
        first = next((t for t in trace if t["phase"] == "ready"), None)
        if first and first["registration"].get("alternatePose") is not None:
            alternative = first["registration"]["alternatePose"]
            result.update(alternateErrorCm=100*math.dist(alternative[:2], first["truth"][:2]),
                          alternateYawDeg=abs(math.degrees(math.remainder(alternative[2]-first["truth"][2], math.tau))))
            if trace[-1]["phase"] == "ready" and trace[-1] is not first:
                result.update(chosenErrorCm=100*math.dist(trace[-1]["pose"][:2], truth[-1,:2]),
                              chosenYawDeg=abs(math.degrees(math.remainder(trace[-1]["pose"][2]-truth[-1,2], math.tau))))
    if not active:
        return result
    # Score the first station handoff independently. Nearest approach
    # alone would count a trajectory that passed through without stopping.
    first_station = next((row for row in trace if row["phase"]=="running" and row.get("completed")==1), None)
    if first_station is not None and task == "repeat" and trace[active[0]].get("approachingStart"):
        origin = teach[0]["truth"]
        result.update(firstStationCm=100*math.dist(first_station["truth"][:2], origin[:2]),
                      firstStationYawDeg=abs(math.degrees(math.remainder(first_station["truth"][2]-origin[2], math.tau))),
                      firstStationSpeedMps=first_station["speed"])
    goal = np.array(teach[0 if task == "loops" else -1]["truth"])
    teach_samples = np.load(folder/"teach.npy").reshape(-1, 22)
    goal_z = teach_samples[0 if task == "loops" else -1, 2]
    result.update(endHeightErrorCm=float(100*(samples[-1, 2]-goal_z)),
                  end3DCm=float(100*np.hypot(np.linalg.norm(truth[-1, :2]-goal[:2]),
                                            samples[-1, 2]-goal_z)))
    if task in ("loss", "moving_loss"):
        lost = [i for i, r in enumerate(trace) if r["phase"] == "blocked" and not r["localized"]]
        result["lossDetected"] = bool(lost)
        if lost:
            i = lost[0]
            j = next((k for k in range(i+1, len(trace)) if trace[k]["localized"]), len(trace))
            if j < len(trace):
                recovered_pose = trace[j]["pose"]
                result.update(recoveryErrorCm=100*math.dist(recovered_pose[:2], truth[j,:2]),
                              recoveryYawDeg=abs(math.degrees(math.remainder(recovered_pose[2]-truth[j,2], math.tau))))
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
