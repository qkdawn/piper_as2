"""Exercise the Lyrical Nav2 packages on the local MuJoCo plant, off the dashboard."""
import json
import math
import os
from pathlib import Path
import shutil
import time

import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped, TwistStamped
from nav2_msgs.action import ComputeRoute, FollowWaypoints
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool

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
    features = [
        dict(type="Feature", properties=dict(id=i, frame="map"), geometry=dict(type="Point", coordinates=xy))
        for i, xy in enumerate(POINTS)
    ]
    for i in range(len(POINTS) - 1):
        features.append(dict(type="Feature", properties=dict(id=10+i, startid=i, endid=i+1),
                             geometry=dict(type="MultiLineString", coordinates=[POINTS[i:i+2]])))
    (WORK / "graph.geojson").write_text(json.dumps(dict(type="FeatureCollection", features=features)))


def patrol_config(programs, params):
    configure(programs, params)
    share = Path(os.environ["CONDA_PREFIX"]) / "share"
    lattice = share / "nav2_smac_planner/sample_primitives/5cm_resolution/0.5m_turning_radius/omni/output.json"
    params["planner_server"]["ros__parameters"]["GridBased"] = dict(
        plugin="nav2_smac_planner::SmacPlannerLattice", allow_unknown=False,
        tolerance=.12, lattice_filepath=str(lattice))
    params["controller_server"]["ros__parameters"]["FollowPath"] = dict(
        plugin="nav2_mppi_controller::MPPIController", motion_model="omni",
        omni=dict(plugin="mppi::OmniMotionModel"), model_dt=.1, time_steps=24, batch_size=500,
        vx_max=.5, vy_max=.5, wz_max=1.4, vy_std=.3, transform_tolerance=.5,
        critics=["ConstraintCritic", "CostCritic", "GoalCritic", "GoalAngleCritic",
                 "PathAlignCritic", "PathFollowCritic", "PathAngleCritic"])

    def add(package, name, **settings):
        programs.insert(-1, (package, name))
        params["lifecycle_manager"]["ros__parameters"]["node_names"].append(name)
        params[name] = {"ros__parameters": dict(use_sim_time=True, **settings)}

    # The smoother defaults clamp lateral acceleration to zero, even with vy enabled.
    add("nav2_velocity_smoother", "velocity_smoother", smoothing_frequency=10., velocity_timeout=.5,
        max_velocity=[.55, .55, 1.5], min_velocity=[-.55, -.55, -1.5],
        max_accel=[1.5, 1.5, 2.5], max_decel=[-1.5, -1.5, -2.5])
    add("nav2_collision_monitor", "collision_monitor", base_frame_id="base_footprint", odom_frame_id="odom",
        cmd_vel_in_topic="cmd_vel_smoothed", cmd_vel_out_topic="cmd_vel", transform_tolerance=.5,
        source_timeout=1., observation_sources=["scan"], scan=dict(type="scan", topic="scan"),
        polygons=["CheckBase"], CheckBase=dict(type="circle", radius=.56, action_type="stop",
                                               min_points=2, visualize=False))
    add("nav2_behaviors", "behavior_server", robot_base_frame="base_footprint")
    add("nav2_route", "route_server", base_frame="base_footprint", graph_filepath=str(WORK / "graph.geojson"),
        edge_cost_functions=["DistanceScorer"], DistanceScorer=dict(plugin="nav2_route::DistanceScorer"))
    add("nav2_bt_navigator", "bt_navigator", robot_base_frame="base_footprint",
        transform_tolerance=.5, navigators=["navigate_to_pose"],
        navigate_to_pose=dict(plugin="nav2_bt_navigator::NavigateToPoseNavigator"),
        default_nav_to_pose_bt_xml=str(share / "nav2_bt_navigator/behavior_trees/navigate_w_replanning_time.xml"))
    add("nav2_waypoint_follower", "waypoint_follower", stop_on_failure=True,
        waypoint_task_executor_plugin="wait_at_waypoint",
        wait_at_waypoint=dict(plugin="nav2_waypoint_follower::WaitAtWaypoint",
                              enabled=True, waypoint_pause_duration=250))
    # Only the monitor publishes the final velocity consumed by the synthetic plant.
    for i, (package, name) in enumerate(programs):
        if name in ("controller_server", "behavior_server", "velocity_smoother"):
            programs[i] = (package, name, "-r", "cmd_vel:=cmd_vel_nav")


def check(node, children):
    route = ActionClient(node, ComputeRoute, "compute_route")
    patrol = ActionClient(node, FollowWaypoints, "follow_waypoints")
    active = Bool()
    node.create_subscription(Bool, "/lifecycle_manager/managed_nodes_activated",
                             lambda msg: setattr(active, "data", msg.data),
                             QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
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

    def run(client, goal, feedback=None):
        request = client.send_goal_async(goal, feedback_callback=feedback)
        until(request.done, 5, "goal request")
        handle = request.result()
        if not handle.accepted:
            raise RuntimeError(f"Rejected {type(goal).__name__}")
        result = handle.get_result_async()
        until(result.done, 30, type(goal).__name__)
        response = result.result()
        if response.status != 4 or response.result.error_code:
            raise RuntimeError(f"{type(goal).__name__}: {response.result.error_msg}")
        return response.result

    until(lambda: active.data and node.tf_pose and node.pose and len(node.costs) == 2
          and route.server_is_ready() and patrol.server_is_ready(), 20, "startup")
    plan = run(route, ComputeRoute.Goal(start_id=0, goal_id=2, use_start=True, use_poses=False))
    ids = [wp.nodeid for wp in plan.route.nodes]
    if ids != [0, 1, 2]:
        raise RuntimeError(f"Unexpected route {ids}")
    request = FollowWaypoints.Goal()
    for wp in plan.route.nodes[1:]:
        pose = PoseStamped()
        pose.header.frame_id = "map"
        pose.pose.position = wp.position
        pose.pose.orientation.w = 1.
        request.poses.append(pose)
    seen = set()
    node.phase = "running"
    result = run(patrol, request, lambda event: seen.add(event.feedback.current_waypoint))
    node.phase = "braking"
    until(lambda: np.linalg.norm(node.plant.d.qvel) < .015, 3, "braking")
    error = math.dist(node.plant.d.qpos[:2], POINTS[-1])
    report = dict(simulation=True, route=ids, waypoints=sorted(seen), missed=len(result.missed_waypoints),
                  travel_m=node.plant.travel, contacts=node.plant.contacts, error_m=error, peak_vy=lateral)
    if result.missed_waypoints or seen != {0, 1} or error >= .3 or min(lateral.values()) <= .01:
        raise RuntimeError(f"Patrol check failed: {report}")
    publish_result(WORK, "result.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    if not LYRICAL:
        raise RuntimeError("Requires the isolated Lyrical experiment")
    with isolated_ros():
        prepare_fixture()
        mission = Mission(False, WORK)
        with services(mission, WORK, patrol_config) as processes:
            check(mission, processes)
