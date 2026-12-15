"""Exercise the Lyrical Nav2 packages on the local MuJoCo plant, off the dashboard."""
import json
import math
from pathlib import Path
import shutil
import time

import rclpy
from geometry_msgs.msg import TwistStamped

from as2_localization.experiment import publish_result, revision
from as2_localization.mission import Mission, SCENE, ZERO
from as2_localization.runtime import LYRICAL, isolated_ros, services
from as2_localization.tracking import configure

WORK = Path("patrol").resolve()
POINTS = [(0., 0.), (0., .85), (0., 1.65)]


def prepare_fixture():
    arena = Path("arena")
    if not (arena / "survey.json").is_file():
        raise RuntimeError("Run --lyrical mission --demo --rebuild first")
    survey = json.loads((arena / "survey.json").read_text())
    if survey["scene"] != SCENE or survey["id"] != revision(arena):
        raise RuntimeError("Rebuild the Lyrical simulation map for the current arena")
    WORK.mkdir(exist_ok=True)
    (WORK / "result.json").unlink(missing_ok=True)
    for name in ("room.pgm", "room.yaml"):
        shutil.copyfile(arena / name, WORK / name)


def check(node, children):
    seen = set()
    lateral = dict.fromkeys(("cmd_vel_nav", "cmd_vel_smoothed", "cmd_vel"), 0.)

    def observe(topic, msg):
        lateral[topic] = max(lateral[topic], abs(msg.twist.linear.y))

    for topic in lateral:
        node.create_subscription(TwistStamped, topic, lambda msg, key=topic: observe(key, msg), 10)

    def until(ready, timeout, stage):
        deadline = time.monotonic() + timeout
        while not ready():
            if any(child.poll() is not None for child in children):
                raise RuntimeError(f"Nav2 process exited during {stage}, see {WORK}")
            if time.monotonic() > deadline:
                raise TimeoutError(f"{stage}, see {WORK}")
            drive = node.vel if node.phase == "running" and node.iteration - node.received < 4 else ZERO
            node.advance(drive)
            end = time.monotonic() + .064
            while time.monotonic() < end:
                rclpy.spin_once(node, timeout_sec=.005)

            node.update()
            if node.phase == "blocked":
                raise RuntimeError(f"Patrol stopped at {stage}: {node.note}")
            if node.phase == "running":
                seen.add(node.completed)

    until(lambda: node.phase == "ready", 20, "startup")
    node.process(dict(op="patrol", waypoints=[[*xy, 0.] for xy in POINTS[1:]]))
    until(lambda: node.phase == "preview", 15, "route preview")
    if node.route_ids != [0, 1, 2] or not node.path_xy or node.plant.travel > .001:
        raise RuntimeError(f"Invalid stationary preview: {node.route_ids}")
    node.process(dict(op="go"))
    until(lambda: node.phase == "arrived", 30, "patrol")
    error = math.dist(node.plant.d.qpos[:2], POINTS[-1])
    report = dict(simulation=True, route=node.route_ids, waypoints=sorted(seen),
                  missed=len(node.waypoints) - node.completed, travel_m=node.plant.travel,
                  contacts=node.plant.contacts, error_m=error, peak_vy=lateral)
    if report["missed"] or seen != {0, 1} or error >= .3 or min(lateral.values()) <= .01:
        raise RuntimeError(f"Patrol check failed: {report}")
    publish_result(WORK, "result.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    if not LYRICAL:
        raise RuntimeError("Requires the isolated Lyrical experiment")
    with isolated_ros():
        prepare_fixture()
        mission = Mission(False, WORK)
        with services(mission, WORK, configure) as processes:
            check(mission, processes)
