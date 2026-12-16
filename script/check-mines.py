"""Validate installed mines through the isolated Lyrical mission and the console's command API."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
from lab.map_archive import preserve  # noqa: E402
from lab.mission import MISSION, MissionRunner  # noqa: E402


def position_error(frame):
    return math.dist(frame["truth"][:2], frame["pose"][:2])


def stats(frame, target):
    return dict(
        contacts=frame["contacts"],
        travel_m=round(frame["travel"], 3),
        registrations=frame["registrations"],
        localization_error_m=round(position_error(frame), 4),
        arrival_error_m=round(math.dist(frame["truth"][:2], target[:2]), 4),
        ground_m=round(frame["ground"], 3),
    )


def validate(key, reuse):
    """A fresh FAST-LIO2 + single-goal demonstration, then restart from disk for two stops."""
    runner = MissionRunner()
    watch = None
    start = time.monotonic()
    report = dict(scene=key, dynamics="planar", success=False)

    def command(op, **payload):
        nonlocal watch
        f = runner.snapshot(watch)
        if op in ("patrol", "go"):
            payload.update(mapId=f["mapId"], mapFrame=f["mapFrame"])
        status, reply = runner.request(
            dict(op=op, run=f["run"], revision=f["revision"], sent_ms=time.time() * 1000, **payload)
        )
        if status != 200:
            raise RuntimeError(reply["error"])
        watch = reply.get("watch")

    def wait_for(phase, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            f = runner.snapshot(watch)
            if f["phase"] == phase:
                return f
            if f["phase"] in ("blocked", "error", "paused", "unmapped"):
                raise RuntimeError(f"{f['phase']}: {f['note']}")
            time.sleep(0.05)
        raise TimeoutError(f"Waiting for {phase}, last phase {f['phase']}")

    command("scene", scene=key)
    work, meta = runner.work, runner.scene
    if key == "arena":
        raise ValueError("Specify an installed mine")
    work.mkdir(parents=True, exist_ok=True)
    report["version"] = meta["version"]
    try:
        if not reuse:
            preserve(work, meta)
            with (work / "demo-err.log").open("wb") as log:
                subprocess.run(
                    [*MISSION, "--scene", key, "--version", meta["version"], "--demo", "--rebuild"],
                    cwd=ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=log,
                    check=True,
                    timeout=220,
                )
            report["mapping_and_single_s"] = round(time.monotonic() - start, 2)
        demo = runner.artifact("demo.json")
        survey = json.loads((work / "survey.json").read_text())
        last = demo["frames"][-1]
        report.update(scans=survey["scans"], map_id=demo["id"], single=stats(last, meta["goal"]))
        if (
            not demo["survey"]
            or survey["id"] != demo["id"]
            or survey["scene"] != meta["version"]
            or last["phase"] != "arrived"
            or report["single"]["arrival_error_m"] >= 0.3
            or not last["localized"] or not last["registrations"]
            or any(f["contacts"] for f in demo["survey"] + demo["frames"])
        ):
            raise RuntimeError("Demonstration failed or map was replaced")
        del demo
        start = time.monotonic()
        command("launch")
        ready = wait_for("ready", 75)
        report.update(
            reload_to_ready_s=round(time.monotonic() - start, 2),
            initial_error_m=round(position_error(ready), 4),
            initial_registrations=ready["registrations"],
        )
        if (
            ready["sceneVersion"] != meta["version"]
            or not ready["localized"]
            or not ready["registrations"]
            or position_error(ready) >= 0.3
            or ready["contacts"]
            or sum(r < 15 for r in ready["scan"]) < 5
        ):
            raise RuntimeError("Invalid localization or scan")
        command("drive", vx=0.18, vy=0.0, wz=0.0, gait="walk", down=False)
        wait_for("manual", 5)
        # Let the simulation's own dead-man timeout brake the base.
        stationary = wait_for("ready", 5)
        report["manual_m"] = round(stationary["travel"], 4)
        if not 0.01 < stationary["travel"] < 0.2 or stationary["contacts"]:
            raise RuntimeError("Teleoperation or watchdog failed")
        command("patrol", waypoints=[dict(x=x, y=y, yaw=None) for x, y in meta["patrol"]])
        preview = wait_for("preview", 25)
        if preview["route_ids"] != [0, 1, 2] or not preview["path"]:
            raise RuntimeError("Invalid two-stop preview")
        command("go")
        finish = wait_for("arrived", 80)
        report["patrol"] = dict(stats(finish, meta["patrol"][-1]), completed=finish["completed"])
        if finish["contacts"] or finish["completed"] != 2 or report["patrol"]["arrival_error_m"] >= 0.3:
            raise RuntimeError("Patrol acceptance failed")
        report["success"] = True
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        report["failure"] = str(exc)
    finally:
        runner.close()
        (work / "acceptance.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8"
        )
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return report["success"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenes", nargs="*", default=["minexplore", "persephone", "niosh-ex", "niosh-sr"])
    parser.add_argument(
        "--reuse-demo", action="store_true", help="require an existing demo with matching hashes"
    )
    args = parser.parse_args()
    checks = [validate(key, args.reuse_demo) for key in args.scenes]
    sys.exit(0 if all(checks) else 1)
