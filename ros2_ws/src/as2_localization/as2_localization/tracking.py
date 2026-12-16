"""Nav2 configuration for the isolated planar MuJoCo plant."""
from copy import deepcopy
import os
from pathlib import Path

from .as2 import RADIUS, CRUISE, SIDESTEP, STOP_RADIUS, TURN
from .runtime import LYRICAL


def configure(programs, params, *, use_scan_matching=True):
    if "slam_toolbox" in params:
        params["slam_toolbox"]["ros__parameters"].update(
            do_loop_closing=False, use_scan_matching=use_scan_matching, minimum_travel_distance=.07,
            minimum_time_interval=.07, map_update_interval=.4)
        return
    programs.insert(-1, ("nav2_controller", "controller_server"))
    params["lifecycle_manager"]["ros__parameters"]["node_names"].append("controller_server")
    params["amcl"]["ros__parameters"].update(
        update_min_a=.025, update_min_d=.03, min_particles=180, max_particles=340,
        max_beams=90, alpha1=.01, alpha2=.01,
        alpha3=.01, alpha4=.01, alpha5=.01, transform_tolerance=.5)
    params["planner_server"]["ros__parameters"]["GridBased"]["tolerance"] = .1
    params["controller_server"] = {"ros__parameters":dict(
        use_sim_time=True, controller_frequency=10., failure_tolerance=.5,
        min_x_velocity_threshold=.001, min_y_velocity_threshold=.001,
        min_theta_velocity_threshold=.001,
        controller_plugins=["FollowPath"], goal_checker_plugins=["goal_checker"],
        progress_checker=dict(plugin="nav2_controller::SimpleProgressChecker",
                              required_movement_radius=.16, movement_time_allowance=12.),
        goal_checker=dict(plugin="nav2_controller::SimpleGoalChecker", xy_goal_tolerance=.13,
                          yaw_goal_tolerance=.12, stateful=True),
        FollowPath=dict(plugin="nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController",
                        desired_linear_vel=.62, lookahead_dist=.47, use_velocity_scaled_lookahead_dist=False,
                        transform_tolerance=.5, use_rotate_to_heading=True, rotate_to_heading_angular_vel=1.2,
                        max_angular_accel=2.4, rotate_to_heading_min_angle=.55,
                        use_collision_detection=True, max_allowed_time_to_collision_up_to_carrot=.75,
                        use_cost_regulated_linear_velocity_scaling=True, cost_scaling_dist=.65,
                        inflation_cost_scaling_factor=4., regulated_linear_scaling_min_speed=.18))}
    controller = params["controller_server"]["ros__parameters"]
    if LYRICAL:
        controller["progress_checker_plugins"] = ["progress_checker"]
    else:
        controller["progress_checker_plugin"] = "progress_checker"
    obstacle = dict(plugin="nav2_costmap_2d::ObstacleLayer", enabled=True,
                    observation_sources="scan", scan=dict(
                        topic="/scan", data_type="LaserScan", clearing=True, marking=True,
                        obstacle_max_range=10., raytrace_max_range=12., min_obstacle_height=-.1))
    common = dict(robot_radius=RADIUS, transform_tolerance=.55, update_frequency=8.,
                  publish_frequency=3., always_send_full_costmap=True,
                  obstacle_layer=obstacle,
                  inflation_layer=dict(plugin="nav2_costmap_2d::InflationLayer",
                                       inflation_radius=.86, cost_scaling_factor=4.))
    params["global_costmap"]["global_costmap"]["ros__parameters"].update(
        plugins=["static_layer", "obstacle_layer", "inflation_layer"], **common)
    local = dict(use_sim_time=True, global_frame="odom", robot_base_frame="base_footprint",
                 resolution=.05, rolling_window=True, width=5, height=5,
                 plugins=["obstacle_layer", "inflation_layer"], **deepcopy(common))
    params["local_costmap"] = {"local_costmap":{"ros__parameters":local}}
    if LYRICAL:
        configure_lyrical(programs, params)


def configure_lyrical(programs, params):
    share = Path(os.environ["CONDA_PREFIX"]) / "share"
    lattice = share / "nav2_smac_planner/sample_primitives/5cm_resolution/0.5m_turning_radius/omni/output.json"
    params["planner_server"]["ros__parameters"]["GridBased"] = dict(
        plugin="nav2_smac_planner::SmacPlannerLattice", allow_unknown=False,
        tolerance=.12, lattice_filepath=str(lattice))
    params["controller_server"]["ros__parameters"]["FollowPath"] = dict(
        plugin="nav2_mppi_controller::MPPIController", motion_model="omni",
        omni=dict(plugin="mppi::OmniMotionModel"), model_dt=.1, time_steps=24, batch_size=500,
        publish_optimal_trajectory=True,
        vx_max=CRUISE, vx_min=-.10, vy_max=0., wz_max=TURN, vy_std=.14, transform_tolerance=.5,
        ax_max=1.5, ax_min=-1.5, ay_max=1.5, az_max=2.5,
        PathAngleCritic=dict(mode=0, cost_weight=6., max_angle_to_furthest=.20, threshold_to_consider=.40),
        GoalAngleCritic=dict(threshold_to_consider=.40),
        PreferForwardCritic=dict(cost_weight=12., threshold_to_consider=.40),
        critics=["ConstraintCritic", "CostCritic", "GoalCritic", "GoalAngleCritic",
                 "PathAlignCritic", "PathFollowCritic", "PathAngleCritic", "PreferForwardCritic"])

    def add(package, name, **settings):
        programs.insert(-1, (package, name))
        params["lifecycle_manager"]["ros__parameters"]["node_names"].append(name)
        params[name] = {"ros__parameters": dict(use_sim_time=True, **settings)}

    # The smoother defaults clamp lateral acceleration to zero, even with vy enabled.
    add("nav2_velocity_smoother", "velocity_smoother", smoothing_frequency=10., velocity_timeout=.5,
        max_velocity=[CRUISE, SIDESTEP, TURN], min_velocity=[-.10, -SIDESTEP, -TURN],
        max_accel=[1.5, 1.5, 2.5], max_decel=[-1.5, -1.5, -2.5])
    add("nav2_collision_monitor", "collision_monitor", base_frame_id="base_footprint", odom_frame_id="odom",
        cmd_vel_in_topic="cmd_vel_smoothed", cmd_vel_out_topic="cmd_vel", transform_tolerance=.5,
        source_timeout=1., observation_sources=["scan"], scan=dict(type="scan", topic="scan"),
        polygons=["CheckBase"], CheckBase=dict(type="circle", radius=STOP_RADIUS, action_type="stop",
                                               min_points=2, visualize=False))
    add("nav2_behaviors", "behavior_server", robot_base_frame="base_footprint")
    add("nav2_route", "route_server", base_frame="base_footprint",
        edge_cost_functions=["DistanceScorer"], DistanceScorer=dict(plugin="nav2_route::DistanceScorer"))
    # A cold FollowPath acknowledgement in WSL can take several hundred ms, past Nav2's 20 ms default.
    add("nav2_bt_navigator", "bt_navigator", robot_base_frame="base_footprint",
        transform_tolerance=.5, default_server_timeout=750, default_cancel_timeout=500,
        navigators=["navigate_to_pose"],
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
