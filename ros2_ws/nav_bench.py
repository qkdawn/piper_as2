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
from geometry_msgs.msg import TwistStamped

from bench_courses import Course, WIDTHS, survey
from as2_localization.experiment import revision
from as2_localization.mines import Terrain
from as2_localization.runtime import isolated_ros, services

ROOT = Path(__file__).resolve().parents[1]
BASE = "f4852b30d3b52154a4043c59b151c6a6adf88835"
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
    profile, seed = options.profile, options.seed
    candidates, round_trip = options.candidates, options.round_trip
    from as2_localization.mission import Mission, SCENE, ZERO
    from as2_localization.tracking import configure

    terrain = Terrain(case) if case in MINES else None
    source = Path.cwd().parents[1]/"runtime"/"arena"
    plant = handoff = None
    if case in COURSES:
        terrain = Course(case)
        if options.handoff:
            source, plant, handoff = survey(terrain, terrain.survey, work/"survey")
        else:
            source = survey(terrain)
        points = [terrain.goal]
    else:
        if terrain:
            source = survey(terrain, options.survey_via)
        elif options.mapping == "fastlio":
            source = survey(None)
        points = [[x, y, None] for x, y in terrain.patrol] if terrain else CASES[case]
    if options.destination:
        points = [options.destination]
    if round_trip:
        points = [*points, [0., 0., None], *points]
    if profile == "A" and len(points) == 1 and points[0][2] is None:
        raise ValueError("Historical single-goal API requires an explicit heading")
    files = ["room.pgm", "room.yaml", "survey.json"]
    if options.mapping == "fastlio":
        files.extend(["fastlio.pcd", "mapping.yaml"])
        shutil.copyfile(source/"fastlio_mapping.log", work/"survey-fastlio.log")
    for name in files:
        shutil.copyfile(source/name, work/name)
    meta = json.loads((work/"survey.json").read_text())
    if meta["id"] != revision(work) or meta["scene"] != (terrain.version if terrain else SCENE):
        raise ValueError("Map fingerprint mismatch")

    def setup(programs, params):
        configure(programs, params)
        if options.mapping == "legacy":
            params["amcl"]["ros__parameters"]["random_seed"] = seed
        local = params["local_costmap"]["local_costmap"]["ros__parameters"]
        if profile == "B":
            local["resolution"] = .05  # isolate motion changes from the later grid experiment
        elif options.local_resolution is not None:
            local["resolution"] = options.local_resolution
        if options.scaling is not None:
            for key in ("global_costmap", "local_costmap"):
                params[key][key]["ros__parameters"]["inflation_layer"]["cost_scaling_factor"] = options.scaling
        result.update(localResolution=local["resolution"], costScaling=local["inflation_layer"]["cost_scaling_factor"])
        if profile == "B":
            ctrl = params["controller_server"]["ros__parameters"]["FollowPath"]
            ctrl.update(vy_std=.14, PathAngleCritic=dict(mode=0, cost_weight=6.,
                        max_angle_to_furthest=.20, threshold_to_consider=.40),
                        GoalAngleCritic=dict(threshold_to_consider=.40),
                        PreferForwardCritic=dict(cost_weight=12., threshold_to_consider=.40))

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
    trace, commands, cycles, outputs = [], [], [], []

    def observe(msg, topic):
        if topic == "cmd_vel_nav":
            stamp = msg.header.stamp
            outputs.append([node.iteration, time.monotonic(), stamp.sec+stamp.nanosec*1.e-9])
        v = msg.twist
        commands.append([node.iteration, topic, v.linear.x, v.linear.y, v.angular.z])

    for key in ("cmd_vel_nav", "cmd_vel_smoothed", "cmd_vel"):
        node.create_subscription(TwistStamped, key, lambda m, k=key: observe(m, k), 20)
    result = dict(case=case, profile=profile, mapping=options.mapping, seed=seed, map=meta["id"], scene=meta["scene"],
                  points=points, revision=BASE if profile == "A" else git("rev-parse", "HEAD").decode().strip())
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
                if getattr(node, "released", None) is not None:
                    node.spin_to(node.released+.030)
                else:
                    end = advanced+.064
                    while time.monotonic() < end:
                        rclpy.spin_once(node, timeout_sec=.005)
                node.update()
                if getattr(node, "lio", None) and node.lio.marks:
                    marks = (started, *node.lio.marks, advanced, time.monotonic())
                    cycles.append([node.iteration, node.phase, started,
                                   *[round((b-a)*1000, 4) for a,b in zip(marks, marks[1:])],
                                   node.lio.raw_ns, node.lio.last, node.released, node.pacing_ms])
                if candidates and node.candidates and "candidateSample" not in result:
                    result["candidateSample"] = node.candidates
                trace.append([node.iteration, node.phase, *node.plant.d.qpos.tolist(),
                              *node.plant.d.sensordata[[0, 1, 5]].tolist(), *node.position()])
                if node.phase == "blocked":
                    raise RuntimeError(node.note)
            raise TimeoutError(node.phase)

        try:
            until(lambda: node.phase == "ready")
            if options.mapping == "fastlio":
                result.update(registrationSource=node.lio.source, registrationHint=options.hint, initialEstimate=node.position(), initialTruth=node.plant.d.qpos.tolist(),
                              mapPoints=meta["points"], surveyFrames=meta["odometryFrames"])
            if case == "T09":
                node.process(dict(op="crate", point=[2.25, 0.]))
            if len(points) > 1:
                node.process(dict(op="patrol", waypoints=points, candidates=candidates, loops=2 if case == "T12" else 1))
            else:
                node.process(dict(op="plan", goal=points[0], candidates=candidates))
            until(lambda: node.phase == "preview")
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
        log = getattr(node, "controller_log", work/"controller_server.log").read_text(errors="replace")
        monitor = (work/"collision_monitor.log").read_text(errors="replace")
        result["monitorStops"] = monitor.count("Robot to stop due to")
        result["invalidSourceStops"] = monitor.count("Robot to stop due to invalid source")
        result["missedRateWarnings"] = log.count("Control loop missed its desired rate")
        config = (work/"localization.yaml").read_text().replace(str(work), "<work>")
        result["configSha256"] = hashlib.sha256(config.encode()).hexdigest()
        if options.mapping == "fastlio":
            result.update(odometryFrames=node.lio.iteration, registrations=node.lio.matches)
        if candidates and not result.get("candidateSample"):
            result["failure"] = "No MPPI candidate sample received"
        result["passed"] = (node.phase == "arrived" and not result.get("failure") and
                            case != "T14" and not result["contacts"] and result["error"] < .28
                            and (result["yaw"] is None or result["yaw"] < .22))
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
            from bench_cadence import cadence
            result["cadence"] = cadence(log, outputs)
            (work/"cadence.json").write_text(json.dumps(dict(
                columns=["tick", "phase", "steadyS", "sensorMs", "sendMs", "lioWaitMs", "convertMs",
                         "registerMs", "projectMs", "publishIncludingPaceMs", "dispatchMs", "rawNs", "frameNs", "releaseS", "paceMs"], cycles=cycles,
                nav=outputs, navColumns=["tick", "steadyS", "rosStampS"])))
        (work/"trace.json").write_text(json.dumps(dict(trace=trace, commands=commands)))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--restore", help="repeat the options of a previous batch in this runtime")
    parser.add_argument("--mapping", choices=("legacy", "fastlio"))
    parser.add_argument("--handoff", action="store_true", help="fresh round-trip course survey, stationary reload")
    parser.add_argument("--hint", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="optional independent coarse map pose for repetitive geometry, still requires ICP")
    parser.add_argument("--start", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="displace only the simulated plant before blind FAST-LIO map registration")
    parser.add_argument("--profile", choices=list("ABC"), default="C")
    parser.add_argument("--survey-via", type=float, nargs=2, action="append", metavar=("X", "Y"),
                        help="repeat for odometry survey stations, return automatically, isolated SLAM cache")
    parser.add_argument("--destination", type=float, nargs=3, metavar=("X", "Y", "YAW"),
                        help="one directed goal in the selected mine map (m, m, rad)")
    parser.add_argument("--round-trip", action="store_true", help="mine patrol via spawn and back to the last station")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--candidates", action="store_true")
    variables = parser.add_mutually_exclusive_group()
    variables.add_argument("--local-resolution", type=float, choices=[.01, .02, .025, .05])
    variables.add_argument("--scaling", type=float, help="C only: isolated cost_scaling_factor trial")
    parser.add_argument("--reason", help="hypothesis for this candidate")
    parser.add_argument("--seed", type=int, default=42)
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
    if args.mapping is None:
        args.mapping = "legacy" if args.profile in ("A", "B") else "fastlio"
    if args.mapping not in ("legacy", "fastlio") or (args.profile == "A" and args.mapping != "legacy"):
        parser.error("historical profile A requires --mapping legacy")
    if args.handoff and (args.hint or args.start or args.mapping != "fastlio"
                         or any(c not in COURSES for c in args.cases)):
        parser.error("--handoff requires FAST-LIO courses without --hint or --start")
    if args.hint and (args.mapping != "fastlio" or not all(map(math.isfinite, args.hint))):
        parser.error("--hint requires fastlio and a finite pose")
    if args.start and (args.mapping != "fastlio" or not all(map(math.isfinite, args.start))):
        parser.error("--start requires fastlio and a finite pose")
    os.environ["AS2_MAPPING"] = args.mapping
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
    if args.profile not in ("A", "B", "C") or type(args.seed) != int or not 0 <= args.seed < 2**31:
        parser.error("invalid profile or AMCL seed")
    if args.local_resolution is not None and (not args.reason or args.profile != "C"):
        parser.error("local costmap trials require profile C and --reason")
    if args.scaling is not None and (not args.reason or args.profile != "C" or not 0 < args.scaling <= 10):
        parser.error("cost scaling trials require profile C, --reason and a value in (0, 10]")
    if args.candidates and "T14" in args.cases:
        parser.error("T14 does not start a controller")
    if args.profile == "A" and args.candidates:
        parser.error("historical profile does not support candidate diagnostics")
    if os.environ.get("AS2_NAV_BENCH") != "1" or args.repeat < 1:
        parser.error("requires isolated benchmark launcher and positive repeat count")
    lio_build = None
    if args.mapping == "fastlio":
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
    if args.profile == "A":
        # Load only the pinned historical mission logic. Keep current isolation checks.
        import as2_localization
        archive = batch/"baseline"
        archive.mkdir()
        for module in ("mission", "patrol", "tracking", "approach"):
            name = module+".py"
            (archive/name).write_bytes(git("show", BASE+":ros2_ws/src/as2_localization/as2_localization/"+name))
        as2_localization.__path__.insert(0, str(archive))
    results = []
    for _ in range(args.repeat):
        for case in args.cases:
            work = batch/f"{len(results):03}-{case}"
            work.mkdir()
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
            results.append(row)
            print({k: v for k, v in row.items() if k not in ("plan", "candidateSample")})
            completed = sum(r["passed"] for r in results)
            (batch/"summary.json").write_text(json.dumps(dict(
                passed=completed, trials=len(results), passRate=completed/len(results))))
            (batch/"report.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    return int(not all(row["passed"] for row in results))


if __name__ == "__main__":
    sys.exit(main())
