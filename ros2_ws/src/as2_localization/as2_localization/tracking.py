"""Nav2 configuration for the isolated planar MuJoCo plant."""
from copy import deepcopy
from .arena import RADIUS
from .runtime import LYRICAL


def configure(programs, params):
    if "slam_toolbox" in params:
        params["slam_toolbox"]["ros__parameters"].update(
            do_loop_closing=False, use_scan_matching=True, minimum_travel_distance=.07,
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
