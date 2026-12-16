"""Isolated Lyrical trials. Use run-offline.sh --lyrical nav-bench."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import rclpy
from bench_cadence import cadence, udp6_delta, udp6_errors
from geometry_msgs.msg import TwistStamped

from bench_courses import Course, WIDTHS, survey
from as2_localization.experiment import revision
from as2_localization.mines import Terrain
from as2_localization.runtime import isolated_ros, services

ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "T01": [[1., 0., 0.]], "T02": [[0., 1.65, 0.]], "T03": [[1., -1., None]],
    "T04": [[-1.4, 0., 0.]], "T05": [[0., 0., math.pi/2]],
    "T11": [[1., 0., -math.pi/2]], "T11-angle": [[1., 0., .21]],
    "T12": [[0., .85, None], [0., 1.65, None]],
    "T13": [[0., 1.8, 0.]], "T14": [[2., 0., 0.]],
}
COURSES = ["T06", "T07", *WIDTHS, "T09", "T10"]
MINES = ["minexplore", "persephone", "persephone-combined", "niosh-sr", "niosh-ex"]


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def trial(case, options, work):
    candidates, round_trip = options.candidates, options.round_trip
    from as2_localization.mission import Mission, SCENE, ZERO
    from as2_localization.tracking import configure

    terrain = Terrain(case) if case in MINES else None
    plant = handoff = None
    if getattr(options, "candidate_map", None):
        source = Path(options.candidate_map)
        points = CASES[case]
    elif getattr(options, "opening", False):
        # The wall belongs exclusively to the physical fixture. Its removal is
        # never reported to the change detector or localization backend.
        terrain = Course("T08")
        from as2_localization.arena_scene import WALLS
        terrain.boxes = [*WALLS, (-1.,-1.82,1.,-1.65)]
        terrain.version = hashlib.sha256(b"arena-removable-partition-v1").hexdigest()
        source, _, _ = survey(terrain, [(0.,1.65)], work/"before")
        if options.opening != "live":
            terrain.boxes.pop()
        points = CASES[case]
    elif getattr(options, "frontier", False):
        source, plant, handoff = survey(None, [(0.,0.)], work/"boot")
        points = [[0.,0.,None]]
    elif case in COURSES:
        terrain = Course(case)
        if options.handoff:
            source, plant, handoff = survey(terrain, terrain.survey, work/"survey")
        else:
            source = survey(terrain)
        points = [terrain.goal]
    else:
        source = survey(terrain, options.survey_via)
        points = [[x, y, None] for x, y in terrain.patrol] if terrain else CASES[case]
    if options.destination:
        points = [options.destination]
    if round_trip:
        points = [*points, [0., 0., None], *points]
    files = ["room.pgm", "room.yaml", "survey.json", "fastlio.pcd", "mapping.yaml"]
    if getattr(options, "candidate_map", None):
        files.remove("mapping.yaml")
    else:
        shutil.copyfile(source/"fastlio_mapping.log", work/"survey-fastlio.log")
    for name in files:
        shutil.copyfile(source/name, work/name)
    meta = json.loads((work/"survey.json").read_text())
    if meta["id"] != revision(work) or meta["scene"] != (terrain.version if terrain else SCENE):
        raise ValueError("Map fingerprint mismatch")

    def setup(programs, params):
        configure(programs, params)
        local = params["local_costmap"]["local_costmap"]["ros__parameters"]
        if options.local_resolution is not None:
            local["resolution"] = options.local_resolution
        if options.scaling is not None:
            for key in ("global_costmap", "local_costmap"):
                params[key][key]["ros__parameters"]["inflation_layer"]["cost_scaling_factor"] = options.scaling
        result.update(localResolution=local["resolution"], costScaling=local["inflation_layer"]["cost_scaling_factor"])

    node = Mission("localization", work, terrain, plant) if plant else Mission("localization", work, terrain)
    if handoff:
        node.resume_survey(handoff)
    node.path_diagnostics = []
    start_travel = node.plant.travel
    if options.hint:
        node.lio.hint = tuple(options.hint)
    if options.start:
        import mujoco
        node.plant.d.qpos[:] = options.start
        mujoco.mj_forward(node.plant.model, node.plant.d)
        if node.plant.d.ncon:
            node.destroy_node()
            raise ValueError("Test start intersects an obstacle")
    trace, commands, cycles, outputs, delivery = [], [], [], [], []

    def observe(msg, topic, info):
        if topic == "cmd_vel_nav":
            stamp = msg.header.stamp
            outputs.append([node.iteration, time.monotonic(), stamp.sec+stamp.nanosec*1.e-9])
            delivery.append([info["source_timestamp"], info["received_timestamp"], time.time_ns()])
        v = msg.twist
        commands.append([node.iteration, topic, v.linear.x, v.linear.y, v.angular.z])

    for key in ("cmd_vel_nav", "cmd_vel_smoothed", "cmd_vel"):
        node.create_subscription(TwistStamped, key, lambda m, info, k=key: observe(m, k, info), 20)
    result = dict(case=case, profile=options.profile, mapping=options.mapping, map=meta["id"], scene=meta["scene"],
                  points=points, revision=git("rev-parse", "HEAD").decode().strip())
    ready_errors = None
    with services(node, work, setup) as children:
        def until(predicate, limit=450):
            for _ in range(limit):
                if predicate():
                    return
                if any(p.poll() is not None for p in children):
                    raise RuntimeError("Nav2 exited")
                moving = node.phase == "running" and node.iteration-node.received < 4
                started = time.monotonic()
                node.advance(node.vel if moving or node.phase == "manual" else ZERO)
                advanced = time.monotonic()
                if node.released is not None:
                    node.spin_to(node.released+.030)
                    # Give a late control pipeline a bounded chance to drain
                    # before starting the next scan on the same executor.
                    if (node.phase == "running" and outputs
                            and outputs[-1][0] == node.iteration-1):
                        node.spin_to(node.released+.045)
                else:
                    end = advanced+.064
                    while time.monotonic() < end:
                        rclpy.spin_once(node, timeout_sec=.005)
                node.update()
                if node.lio.marks:
                    marks = (started, *node.lio.marks, advanced, time.monotonic())
                    cycles.append([node.iteration, node.phase, started,
                                   *[round((b-a)*1000, 4) for a,b in zip(marks, marks[1:])],
                                   node.lio.raw_ns, node.lio.last, node.released, node.pacing_ms, *node.lio.pair_ms])
                if candidates and node.candidates and "candidateSample" not in result:
                    result["candidateSample"] = node.candidates
                trace.append([node.iteration, node.phase, *node.plant.d.qpos.tolist(),
                              *node.plant.d.sensordata[[0, 1, 5]].tolist(), *node.position()])
                if node.phase == "blocked":
                    if node.explorer and node.explorer.active and node.evaluation is None:
                        continue  # Explore Lite can request a different unexecuted preview.
                    raise RuntimeError(node.note)
            raise TimeoutError(node.phase)

        try:
            until(lambda: node.phase == "ready")
            ready_errors = udp6_errors()
            result.update(registrationSource=node.lio.source, registrationHint=options.hint, initialEstimate=node.position(), initialTruth=node.plant.d.qpos.tolist(),
                          mapPoints=meta["points"], surveyFrames=meta["odometryFrames"])
            if getattr(options, "opening", False) == "live":
                # Rebuild only the stationary physical fixture. The estimator,
                # clocks, registration, memory process and map are not reset.
                import mujoco
                from as2_localization.arena import Arena
                until(node.stationary)
                old = node.plant
                terrain.boxes.pop()
                changed = Arena(terrain)
                changed.d.time = old.d.time
                changed.d.qpos[:] = old.d.qpos
                changed.d.qvel[:] = old.d.qvel
                changed.travel, changed.contacts = old.travel, old.contacts
                mujoco.mj_forward(changed.model, changed.d)
                changed.enable_lidar3d()
                node.plant = changed
            if getattr(options, "resume_exploration", False):
                node.process(dict(op="patrol", waypoints=points))
                until(lambda: node.phase == "preview")
                node.process(dict(op="go"))
                until(lambda: node.phase == "running")
                node.process(dict(op="pause"))
                until(lambda: node.stationary() and node.done.done())
                result.update(total=len(points), startTick=node.iteration)
                original = [list(p) for p in node.waypoints]
                node.process(dict(op="explore"))
                until(lambda: node.phase == "preview" or not node.explorer.active, 100)
                if node.phase != "preview":
                    raise RuntimeError(node.note or "No reachable frontier")
                result["excursion"] = node.goal
                node.process(dict(op="go"))
                until(lambda: node.phase == "paused", 700)
                if not node.explorer.visited or original != node.waypoints:
                    raise RuntimeError("Interrupted patrol did not restore")
                result["restored"] = node.waypoints
                node.process(dict(op="resume"))
                until(lambda: node.phase == "arrived", 1200)
            if getattr(options, "loss", False):
                original = node.lio.locator.locate
                node.lio.locator.locate = lambda *args, **kwargs: None
                before = node.plant.travel
                until(lambda: not node.has_localization(), 35)
                count = node.lio.memory.sent if node.lio.memory else None
                node.process(dict(op="plan", goal=points[0]))
                end = node.iteration+10
                until(lambda: node.iteration >= end)
                if (node.phase != "ready" or node.goal or node.plant.travel != before or
                        (node.lio.memory and node.lio.memory.sent != count)):
                    raise RuntimeError("Loss lockout failed")
                node.lio.locator.locate = original
                start = time.monotonic()
                node.process(dict(op="relocalize"))
                until(lambda: node.phase == "ready")
                result.update(recoveredS=time.monotonic()-start, recoveredPose=node.position())
            if getattr(options, "gates", None):
                from check_gates import exercise, check_selection
                exercise(node, until, options.gates, meta["id"], result)
            if case == "T09":
                node.process(dict(op="crate", point=[2.25, 0.]))
            if not getattr(options, "resume_exploration", False):
                if getattr(options, "frontier", False):
                    node.process(dict(op="explore"))
                    until(lambda: node.phase == "preview" or not node.explorer.active, 100)
                    if node.phase != "preview":
                        raise RuntimeError(node.note or "No reachable frontier")
                    points[0] = list(node.goal)
                    result["frontier"] = node.goal
                elif len(points) > 1:
                    node.process(dict(op="patrol", waypoints=points, candidates=candidates, loops=2 if case == "T12" else 1))
                else:
                    node.process(dict(op="plan", goal=points[0], candidates=candidates))
                until(lambda: node.phase == "preview")
                if getattr(options, "gates", None):
                    check_selection(work, [0,1] if options.gates == "reopen" else [0,2,3,1])
                result["plan"] = node.path_xy
                (work/"costmaps.json").write_text(json.dumps({
                    key: node.dirty.get(key) for key in ("global", "local")}))
                result["startTick"] = node.iteration
                result["total"] = len(points)*node.loops
                node.process(dict(op="go"))
                if case in ("T10", "T13"):
                    until(lambda: node.plant.travel-start_travel > .18)
                    if case == "T10":
                        node.process(dict(op="crate", point=[2.25, 0.]))
                        if node.plant.crate is None:
                            raise RuntimeError("Temporary obstacle was rejected")
                        remove_at = node.iteration + 35
                        until(lambda: node.iteration >= remove_at and node.phase == "running")
                        node.process(dict(op="crate", point=None))
                    else:
                        node.process(dict(op="pause"))
                        until(lambda: node.stationary() and node.done.done())
                        node.process(dict(op="drive", velocity=[.1, 0., 0.], gait="trot", down=False))
                        if node.phase != "manual":
                            raise RuntimeError("takeover failed")
                        stop = node.iteration+3
                        until(lambda: node.iteration >= stop)
                        node.process(dict(op="pause"))
                        until(node.stationary)
                        node.process(dict(op="resume"))
                until(lambda: node.phase == "arrived", 1200)
        except (RuntimeError, TimeoutError) as error:
            result["failure"] = str(error)
        x, y, a = node.plant.d.qpos
        result["completed"] = (result["total"] if node.phase == "arrived" else
                               (node.loop_number-1)*len(points)+node.completed)
        result.update(phase=node.phase, contacts=node.plant.contacts, distance=node.plant.travel-start_travel,
                      error=math.dist((x, y), points[-1][:2]),
                      yaw=None if points[-1][2] is None else abs(math.remainder(a-points[-1][2], math.tau)))
        logs = node.controller_log.parent
        log = node.controller_log.read_text(errors="replace")
        monitor = (logs/"collision_monitor.log").read_text(errors="replace")
        result["monitorStops"] = monitor.count("Robot to stop due to")
        result["invalidSourceStops"] = monitor.count("Robot to stop due to invalid source")
        result["missedRateWarnings"] = log.count("Control loop missed its desired rate")
        config = (work/"localization.yaml").read_text().replace(str(work), "<work>")
        result["configSha256"] = hashlib.sha256(config.encode()).hexdigest()
        result.update(odometryFrames=node.lio.iteration, registrations=node.lio.matches)
        if candidates and not result.get("candidateSample"):
            result["failure"] = "No MPPI candidate sample received"
        result["passed"] = (node.phase == "arrived" and not result.get("failure") and
                            case != "T14" and not result["contacts"] and result["error"] < .28
                            and (result["yaw"] is None or result["yaw"] < .22))
        if getattr(options, "opening", False):
            result["openings"] = node.explorer.changes
            # Evaluate the detected wall only after motion. No coordinates
            # from this score go back to exploration or the map.
            if not any(abs(y+1.65) < .25 and abs(x)<.9 for x,y in result["openings"]):
                result.update(passed=False, failure=result.get("failure") or "Opening not confirmed")
        if case == "T14":
            result["passed"] = (node.phase == "blocked" and node.plant.travel == start_travel and
                                result.get("failure") == "没有可通行路径，请另选目标" and not node.plant.contacts)
        if getattr(node, "evaluation", None):
            metrics = node.evaluation.report(node.position(), node.goal, node.plant.contacts)["evaluation"]
            result["metrics"] = list(metrics)
            result.update(metrics)
        if points[-1][2] is None:
            result["yawErrorRad"] = None
        result["motionS"] = .1*sum(t[1] in ("starting", "running", "braking") for t in trace)
        result["integrated"] = dict(lateralM=.1*sum(abs(t[6]) for t in trace),
                                    reverseM=.1*sum(max(-t[5], 0.) for t in trace),
                                    rotationRad=.1*sum(abs(t[7]) for t in trace))
        if node.path_diagnostics:
            (work/"paths.json").write_text(json.dumps(node.path_diagnostics))
        if cycles:
            result["udp6ErrorsAfterReady"] = udp6_delta(ready_errors, udp6_errors())
            result["cadence"] = cadence(log, outputs)
            (work/"cadence.json").write_text(json.dumps(dict(
                columns=["tick", "phase", "steadyS", "sensorMs", "sendMs", "lioWaitMs", "convertMs",
                         "registerMs", "projectMs", "publishIncludingPaceMs", "dispatchMs", "rawNs", "frameNs", "releaseS", "paceMs",
                         "odomArrivalMs", "cloudArrivalMs"], cycles=cycles,
                delivery=delivery, deliveryColumns=["sourceNs", "receivedNs", "callbackNs"],
                nav=outputs, navColumns=["tick", "steadyS", "rosStampS"])))
        (work/"trace.json").write_text(json.dumps(dict(trace=trace, commands=commands)))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--restore", help="repeat the options of a previous batch in this runtime")
    parser.add_argument("--mapping", choices=["fastlio"], default="fastlio")
    parser.add_argument("--handoff", action="store_true", help="fresh round-trip course survey, stationary reload")
    parser.add_argument("--hint", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="optional independent coarse map pose for repetitive geometry, still requires ICP")
    parser.add_argument("--start", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="displace only the simulated plant before blind FAST-LIO map registration")
    parser.add_argument("--profile", choices=["C"], default="C")
    parser.add_argument("--survey-via", type=float, nargs=2, action="append", metavar=("X", "Y"),
                        help="repeat for odometry survey stations, return automatically, isolated FAST-LIO2 cache")
    parser.add_argument("--destination", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="one directed goal in the selected mine map (m, m, rad)")
    parser.add_argument("--round-trip", action="store_true", help="mine patrol via spawn and back to the last station")
    parser.add_argument("--loss", action="store_true", help="T01 reject registration until loss, then reacquire")
    parser.add_argument("--resume-exploration",action="store_true",
                        help="pause a T12 patrol, visit a frontier and resume the patrol")
    parser.add_argument("--candidate-map", help="validate a separate exported indoor candidate on T01")
    parser.add_argument("--opening-live", dest="opening", action="store_const", const="live",
                        help="remove a wall during an already localized T02 session")
    parser.add_argument("--opening", action="store_true", help="T02 daily patrol past a removed wall")
    parser.add_argument("--frontier", action="store_true", help="Explore Lite from the initial scan on T01")
    parser.add_argument("--gates", choices=("detour", "reopen"), help="T02 road change experiment")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--candidates", action="store_true")
    variables = parser.add_mutually_exclusive_group()
    variables.add_argument("--local-resolution", type=float, choices=[.01, .02, .025, .05])
    variables.add_argument("--scaling", type=float, help="isolated cost_scaling_factor trial")
    parser.add_argument("--reason", help="hypothesis for this candidate")
    args = parser.parse_args()
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in [*Path(__file__).parent.glob("*bench*.py"),
                         *(ROOT/"ros2_ws/src/as2_localization/as2_localization").glob("*.py"),
                         ROOT/"ros2_ws/src/as2_localization/as2_localization/navigate.xml",
                         ROOT/"ros2_ws/timed_mppi.cpp"]}
    lock = hashlib.sha256((ROOT/"ros2_ws/lyrical-linux-64.lock").read_bytes()).hexdigest()
    if args.restore is not None:
        if not args.restore or not all(c.isalnum() or c in "-_" for c in args.restore):
            parser.error("invalid batch name")
        saved = json.loads((Path.cwd()/args.restore/"version.json").read_text())
        if saved["source"] != sources or saved["lock"] != lock:
            parser.error("source revision changed, use the recorded commit to reproduce")
        args = argparse.Namespace(**saved["options"])
        if args.local_resolution is not None and args.local_resolution not in (.01, .02, .025, .05):
            parser.error("invalid local grid resolution")
        if saved.get("timing") in ("0", "1"):
            os.environ["AS2_MPPI_TIMING"] = saved["timing"]
    if getattr(args, "resume_exploration", False):
        if args.cases != ["T12"] or os.getenv("AS2_TUNNEL_NETWORK"):
            parser.error("--resume-exploration requires T12 without a preset network")
        os.environ["AS2_EXPLORE"] = "1"
    if getattr(args, "candidate_map", None) and (args.cases != ["T01"] or args.frontier or
            args.start or args.hint or not Path(args.candidate_map).is_absolute()):
        parser.error("--candidate-map requires an absolute path and T01 without a prior")
    if getattr(args, "loss", False) and (args.cases != ["T01"] or args.frontier or args.hint or args.start):
        parser.error("--loss requires T01 without a prior or exploration")
    if getattr(args, "opening", False):
        if (args.cases != ["T02"] or args.gates or args.start or args.hint or
                os.getenv("AS2_TUNNEL_NETWORK") or os.getenv("AS2_RTAB_SURVEY") != "1"
                or not os.getenv("AS2_MEMORY_DIR")):
            parser.error("--opening requires isolated RTAB-Map T02 with memory and no preset")
        os.environ["AS2_EXPLORE"] = "1"
    if getattr(args, "frontier", False):
        if args.cases != ["T01"] or args.gates or args.start or args.hint or os.getenv("AS2_TUNNEL_NETWORK"):
            parser.error("--frontier requires isolated T01 without a preset, hint or network")
        if os.getenv("AS2_RTAB_SURVEY") != "1" or not os.getenv("AS2_MEMORY_DIR"):
            parser.error("--frontier requires RTAB-Map and persistent memory")
        os.environ["AS2_EXPLORE"] = "1"
    if getattr(args, "gates", None) and (args.cases != ["T02"] or os.getenv("AS2_TUNNEL_NETWORK")):
        parser.error("--gates requires T02 without a preset network")
    if args.mapping != "fastlio" or args.profile != "C":
        parser.error("only FAST-LIO2 navigation trials are supported")
    if args.handoff and (args.hint or args.start or any(c not in COURSES for c in args.cases)):
        parser.error("--handoff requires courses without --hint or --start")
    if args.hint and not all(map(math.isfinite, args.hint)):
        parser.error("--hint requires a finite pose")
    if args.start and not all(map(math.isfinite, args.start)):
        parser.error("--start requires a finite pose")
    if not args.cases or any(c not in [*CASES, *COURSES, *MINES] for c in args.cases):
        parser.error("choose from " + ", ".join([*CASES, *COURSES, *MINES]))
    if args.survey_via and (len(args.cases) != 1 or args.cases[0] not in MINES
                            or any(len(xy) != 2 or not all(map(math.isfinite, xy)) for xy in args.survey_via)):
        parser.error("--survey-via requires one mine and finite 2D stations")
    if args.destination and (args.round_trip or len(args.cases) != 1 or args.cases[0] not in MINES
                             or len(args.destination) != 3 or not all(map(math.isfinite, args.destination))):
        parser.error("--destination requires one mine, a finite pose and no --round-trip")
    if args.round_trip and not all(case in MINES for case in args.cases):
        parser.error("--round-trip requires mine scenes")
    if args.local_resolution is not None and not args.reason:
        parser.error("local costmap trials require --reason")
    if args.scaling is not None and (not args.reason or not 0 < args.scaling <= 10):
        parser.error("cost scaling trials require --reason and a value in (0, 10]")
    if args.candidates and "T14" in args.cases:
        parser.error("T14 does not start a controller")
    if os.environ.get("AS2_NAV_BENCH") != "1" or args.repeat < 1:
        parser.error("requires isolated benchmark launcher and positive repeat count")
    from as2_localization.lio_bridge import BINARY
    lio_build = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
                 (BINARY, ROOT/".cache/fast-lio-as2/config/jt128.yaml")}
    if args.restore and saved.get("lioBuild") != lio_build:
        parser.error("FAST-LIO2 binary or JT128 configuration changed")
    batch = Path(tempfile.mkdtemp(prefix=args.profile+"-", dir=Path.cwd()))
    print(batch)
    (batch/"version.json").write_text(json.dumps(dict(
        options=vars(args), head=git("rev-parse", "HEAD").decode().strip(),
        lock=lock, source=sources, lioBuild=lio_build, timing=os.getenv("AS2_MPPI_TIMING")
    ), indent=2))
    results = []
    for _ in range(args.repeat):
        for case in args.cases:
            work = batch/f"{len(results):03}-{case}"
            work.mkdir()
            before = udp6_errors()
            try:
                with isolated_ros():
                    row = trial(case, args, work)
            except Exception as exc:
                row = dict(case=case, mapping=args.mapping, passed=False, failure=repr(exc))
                if (work/"survey.json").exists():
                    row["map"] = json.loads((work/"survey.json").read_text())["id"]
            crashes = [p.stem for p in work.glob("*.log") if any(x in p.read_text(errors="replace")
                       for x in ("Segmentation fault", "Aborted (Signal sent"))]
            if crashes:
                row.update(passed=False, processCrashes=crashes)
            row["udp6Errors"] = udp6_delta(before, udp6_errors())
            results.append(row)
            print({k: v for k, v in row.items() if k not in ("plan", "candidateSample")})
            completed = sum(r["passed"] for r in results)
            (batch/"summary.json").write_text(json.dumps(dict(
                passed=completed, trials=len(results), passRate=completed/len(results))))
            (batch/"report.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    return int(not all(row["passed"] for row in results))


if __name__ == "__main__":
    sys.exit(main())
