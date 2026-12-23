"""ROS SCAN closed loop with ideal planar twist integration, no chassis bridge."""
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic

import numpy as np
import rclpy
from geometry_msgs.msg import TwistStamped, PoseStamped
from nav_msgs.msg import Odometry, Path as Route
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import PointCloud2
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32, read_points_numpy
import yaml

from nav_scan import profile


def run(root, scene):
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Run with run-pose.sh inside an isolated network namespace")
    goal = dict(forward=(1., 0.), lateral=(0., 1.), reverse=(-1., 0.), corridor=(-1., 0.),
                yaw=(1., 0.), gate=(0., 1.), aligned=(0., 1.),
                offset=(.30, 1.25), passage=(0., 1.75), blocked=(0., 1.))[scene]
    initial_yaw = math.pi/2 if scene == "aligned" else 0.
    goal_yaw = math.radians(30) if scene == "yaw" else initial_yaw
    # Two parallel walls in odom. Height samples straddle both collision probes.
    gate = scene in ("gate", "aligned", "offset", "passage", "blocked")
    center = .30 if scene in ("offset", "passage") else 0.
    half_width = .36 if gate or scene == "corridor" else 3.
    if scene == "blocked":
        half_width = .20
    begin = .6 if gate else -2.
    # Both passage endpoints fit, but the straight reference crosses a wall.
    end = 1.10 if scene == "passage" else 2.
    along, across, z = np.mgrid[begin:end+.01:.025, -1.:1.:2j, .1:.81:.05]
    wall = center + across*half_width
    axes = (wall, along) if gate else (along, wall)
    xyz = np.column_stack([a.ravel() for a in (*axes,z)]).astype('f')
    log = Path(os.environ["ROS_HOME"])
    nodes = profile(root)
    params = nodes["/as2_scan/scan_planner_node"]["ros__parameters"]
    tracker = nodes["/as2_scan/closed_loop_controller"]["ros__parameters"]
    tolerance = tracker["finish_dist"]
    for key in ("max_vx", "max_vy", "max_vyaw"):
        params["tracker." + key] = tracker[key]
    radius = params["grid_map.double_cylinder_radius"]
    offset = params["grid_map.double_cylinder_offset"]
    def gap(x, y, yaw):
        # Distance to the closest finite wall segment, including its end caps.
        # Score the two circles in world space independently of SCAN's voxels.
        def distance(x, y):
            a, b = (y,x) if gate else (x,y)
            return math.hypot(max(begin-a, 0., a-end), abs(b-center)-half_width)
        dx, dy = offset*math.cos(yaw), offset*math.sin(yaw)
        return min(distance(x+dx,y+dy), distance(x-dx,y-dy))-radius
    (log/"params.yaml").write_text(yaml.safe_dump(nodes))
    rclpy.init(args=[])
    node = rclpy.create_node("pose_bench", namespace="/as2_scan")
    body = node.create_publisher(Odometry, "body_pose", 1)
    sensor = node.create_publisher(Odometry, "sensor_pose", 1)
    cloud = node.create_publisher(PointCloud2, "cloud", 1)
    route = node.create_publisher(Route, "initial_path", 1)
    cmd = TwistStamped()
    first_motion = None
    def track(msg):
        nonlocal cmd, first_motion
        cmd = msg
        v = msg.twist
        if sent and first_motion is None and any((v.linear.x, v.linear.y, v.angular.z)):
            first_motion = round((monotonic()-sent)*1000, 2)
    node.create_subscription(TwistStamped, "tracking", track, qos_profile_sensor_data)
    seen = set()
    def occupancy(msg):
        if len(seen) == 2 or not msg.width:
            return
        points = read_points_numpy(msg, field_names=['x','y','z'])
        across = points[:,0 if gate else 1] - center
        for side in (-1,1):
            if np.any(np.abs(across - side*half_width) <= params["grid_map.resolution"]):
                seen.add(side)
    node.create_subscription(PointCloud2, "grid_map/occupancy", occupancy, qos_profile_sensor_data)
    odom = Odometry()
    odom.header.frame_id = "odom"
    pose = odom.pose.pose
    pose.position.z = params["grid_map.body_height"]
    path = Route()
    for i in range(1, 6):
        point = PoseStamped()
        point.pose.position.x, point.pose.position.y = (v*i/5 for v in goal)
        heading = initial_yaw + (goal_yaw - initial_yaw)*i/5
        point.pose.orientation.z = math.sin(heading/2)
        point.pose.orientation.w = math.cos(heading/2)
        path.poses.append(point)
    procs = []
    try:
        for exe in ("scan_planner_node", "closed_loop_controller"):
            with (log/exe).open("w") as output:
                procs.append(subprocess.Popen([root/exe, "--ros-args", "--params-file", log/"params.yaml",
                                               "-r", "__ns:=/as2_scan"], stdout=output, stderr=subprocess.STDOUT))
        x = y = peak = 0.
        yaw = initial_yaw
        clearance = gap(x, y, yaw)
        start = previous = monotonic()
        sent = last_pose = last_cloud = 0.
        first_finish = None
        crossing_x = None
        while True:
            rclpy.spin_once(node, timeout_sec=.005)
            now = monotonic()
            if any(p.poll() is not None for p in procs):
                raise RuntimeError(f"SCAN exited, logs in {log}")
            dt, previous = now - previous, now
            v, w = cmd.twist.linear, cmd.twist.angular.z
            c, s = math.cos(yaw), math.sin(yaw)
            vx, vy = c*v.x - s*v.y, s*v.x + c*v.y
            x, y, yaw = x+dt*vx, y+dt*vy, yaw+dt*w
            if scene == "passage" and crossing_x is None and y >= (begin+end)/2:
                crossing_x = round(x, 4)
            peak = max(peak, abs(yaw-initial_yaw))
            clearance = min(clearance, gap(x,y,yaw))
            if now-last_pose >= .01:
                last_pose = now
                pose.position.x, pose.position.y = x, y
                pose.orientation.z, pose.orientation.w = math.sin(yaw/2), math.cos(yaw/2)
                odom.twist.twist.linear.x, odom.twist.twist.linear.y = vx, vy
                odom.twist.twist.angular.z = w
                odom.header.stamp = node.get_clock().now().to_msg()
                body.publish(odom)
                if now-last_cloud >= .05:
                    last_cloud = now
                    sensor.publish(odom)
                    cloud.publish(create_cloud_xyz32(odom.header, xyz))
            if not sent and now-start > 1.5:
                if not all(p.get_subscription_count() for p in (body, sensor, cloud, route)):
                    raise RuntimeError(f"Missing subscriptions, logs in {log}")
                if len(seen) < 2:
                    raise RuntimeError(f"Missing walls {seen}, logs in {log}")
                path.header = odom.header
                sent = monotonic()
                route.publish(path)
                continue
            if sent:
                # /finished denotes the current spline, which can have a substituted goal.
                error = math.dist((x, y), goal)
                finished = cmd.header.frame_id.endswith("/finished")
                if finished and first_finish is None:
                    first_finish = round(now-sent, 3)
                if (finished and error <= tolerance) or now-sent > 12.:
                    break
        print(json.dumps(dict(build=root.name, scene=scene, first_motion_ms=first_motion, spline_finish_s=first_finish,
                              xy_reached=finished and error <= tolerance,
                              x_m=round(x, 4), y_m=round(y, 4), crossing_x_m=crossing_x,
                              seconds=round(now-sent, 3), error_m=round(error, 4),
                              yaw_deg=round(math.degrees(yaw), 2), peak_turn_deg=round(math.degrees(peak), 2),
                              clearance_m=round(clearance, 4), collision=clearance <= 0, log=str(log))))
    finally:
        for p in procs:
            p.terminate()
            p.wait()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
