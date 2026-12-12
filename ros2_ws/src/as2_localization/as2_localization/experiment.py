"""Loopback-only synthetic ROS 2 experiment. No command publishers or navigation execution."""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import time

import numpy as np
import yaml
import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from geometry_msgs.msg import TransformStamped, PoseWithCovarianceStamped
from nav_msgs.msg import Odometry, OccupancyGrid
from nav2_msgs.action import ComputePathToPose
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import LaserScan
from tf2_ros import TransformBroadcaster, StaticTransformBroadcaster
from tf2_msgs.msg import TFMessage

from .fixture import series
from .runtime import services


def revision(work):
    return hashlib.sha256((work/"room.yaml").read_bytes()+(work/"room.pgm").read_bytes()).hexdigest()


def publish_result(work, name, data):
    tmp = work / (name+".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    tmp.replace(work / name)


def save_map(work, msg):
    info = msg.info
    raster = np.array(msg.data).reshape(info.height, info.width)[::-1]
    cells = np.where(raster >= 65, 0, np.where((raster >= 0) & (raster <= 25), 254, 205))
    if not (np.count_nonzero(cells == 0) > 10 and np.count_nonzero(cells == 254) > 100):
        raise ValueError("empty or insufficient occupancy grid")
    name = "room.pgm"
    header = f"P5\n{info.width} {info.height}\n255\n".encode()
    (work/name).write_bytes(header+cells.astype(np.uint8).tobytes())
    p = info.origin.position
    q = info.origin.orientation
    meta = dict(image=name, resolution=info.resolution, origin=[p.x, p.y, 2*math.atan2(q.z, q.w)],
                negate=0, occupied_thresh=.65, free_thresh=.25, mode="trinary")
    (work/"room.yaml").write_text(yaml.safe_dump(meta), encoding="utf8")
    publish_result(work, "grid.json", dict(id=revision(work), source="slam_toolbox", simulation=True,
                   origin=meta["origin"], resolution=info.resolution, width=info.width, height=info.height,
                   pixels=base64.b64encode(cells.astype(np.uint8).tobytes()).decode("ascii")))
    return dict(width=info.width, height=info.height, occupied=int((cells==0).sum()))


class Trial(Node):
    def __init__(self, mode, goal):
        super().__init__("offline_adapter")
        self.goal = goal
        self.mode = mode
        self.mapping = mode == "mapping"
        self.frames = list(series((0., 0.) if self.mapping else (.4, .2), bins=180))
        self.clock_pub = self.create_publisher(Clock, "/clock", 10)
        self.scan_pub = self.create_publisher(LaserScan, "/scan", qos_profile_sensor_data)
        self.odom_pub = self.create_publisher(Odometry, "/odom", 10)
        self.tf = TransformBroadcaster(self)
        self.static = StaticTransformBroadcaster(self)
        projected = TransformStamped()
        projected.header.frame_id = "base_footprint"
        projected.child_frame_id = "virtual_scan"
        projected.transform.rotation.w = 1.
        self.static.sendTransform(projected)
        self.grid = self.pose = self.sent = self.result = None
        self.transforms = set()
        self.map_count = 0
        self.pose_count = 0
        self.last_scan = None
        self.seeded = False
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, "/map", self.map_update, qos)
        self.create_subscription(TFMessage, "/tf", self.tf_update, 100)
        if not self.mapping:
            self.initial = self.create_publisher(PoseWithCovarianceStamped, "/initialpose", 10)
            self.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", self.localized, 10)
            self.planner = ActionClient(self, ComputePathToPose, "/compute_path_to_pose")

    def localized(self, msg):
        self.pose = msg.pose
        self.pose_count += 1
        self.pose_time = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9

    def map_update(self, msg):
        self.grid = msg
        self.map_count += 1

    def tf_update(self, msg):
        for t in msg.transforms:
            self.transforms.add((t.header.frame_id, t.child_frame_id))

    def publish(self, index, stamp):
        pose, speed, scan = self.frames[index]
        t = TransformStamped()
        t.header.stamp = stamp
        t.header.frame_id, t.child_frame_id = "odom", "base_footprint"
        angle = math.atan2(pose[1, 0], pose[0, 0])
        p = t.transform.translation
        p.x, p.y = float(pose[0, 3]), float(pose[1, 3])
        q = t.transform.rotation
        q.z, q.w = math.sin(angle/2), math.cos(angle/2)
        self.tf.sendTransform(t)
        if speed is not None:
            msg = Odometry(header=t.header, child_frame_id=t.child_frame_id)
            msg.pose.pose.position.x, msg.pose.pose.position.y = p.x, p.y
            msg.pose.pose.orientation = q
            v = msg.twist.twist
            v.linear.x, v.linear.y, v.angular.z = map(float, speed)
            self.odom_pub.publish(msg)
        laser = LaserScan()
        laser.header.frame_id = "virtual_scan"
        laser.header.stamp = stamp
        laser.scan_time = .1
        for key, val in scan.items():
            setattr(laser, key, val.tolist() if key == "ranges" else float(val))
        if self.last_scan is not None:
            self.scan_pub.publish(self.last_scan)
        self.last_scan = laser
        if not self.mapping and not self.seeded and self.grid and self.initial.get_subscription_count():
            seed = PoseWithCovarianceStamped()
            seed.header.frame_id = "map"
            seed.header.stamp = stamp
            seed.pose.pose.position.x, seed.pose.pose.position.y = .42, .25
            seed.pose.pose.orientation.w = 1.
            for i in (0, 7, 35):
                seed.pose.covariance[i] = .01
            self.initial.publish(seed)
            self.seeded = True

    def path(self, stamp):
        if not self.pose or self.pose_count < 4 or not self.planner.server_is_ready():
            return
        if stamp.sec+stamp.nanosec/1e9-self.pose_time > .65:
            return
        covariance = self.pose.covariance
        if not all(0 <= covariance[i] < .06 for i in (0, 7, 35)):
            return
        if self.sent is None:
            req = ComputePathToPose.Goal()
            req.planner_id = "GridBased"
            req.goal.header.frame_id = "map"
            req.goal.header.stamp = stamp
            req.goal.pose.position.x, req.goal.pose.position.y, yaw = self.goal
            req.goal.pose.orientation.w = math.cos(yaw/2)
            req.goal.pose.orientation.z = math.sin(yaw/2)
            self.sent = self.planner.send_goal_async(req)
        elif self.sent.done() and not self.result:
            handle = self.sent.result()
            if not handle.accepted:
                raise RuntimeError("planner did not accept preview")
            self.result = handle.get_result_async()

    def run(self, children, work):
        for i in range(340):
            if os.getenv("AS2_DEBUG") and i%40 == 0:
                print(i, self.pose_count, self.scan_pub.get_subscription_count(), self.transforms, flush=True)
            if any(p.poll() is not None for p in children):
                raise RuntimeError("ROS service exited, see runtime logs")
            stamp = Time(nanoseconds=(i+10)*100_000_000).to_msg()
            self.clock_pub.publish(Clock(clock=stamp))
            # Hold a stationary scan during discovery, then repeat the closed measurement loop.
            index = 0 if i < 35 else (i-35) % len(self.frames)
            self.publish(index, stamp)
            deadline = time.monotonic()+.065
            while time.monotonic() < deadline:
                rclpy.spin_once(self, timeout_sec=.005)
            if not self.grid or ("map", "odom") not in self.transforms or i < 78:
                continue
            summary = dict(mode=self.mode, simulation=True, scans=i, bins=180, maps=self.map_count,
                           tf=sorted(self.transforms), odometry="synthetic_landmark_icp")
            if self.mapping:
                return dict(summary, **save_map(work, self.grid))
            self.path(stamp)
            if self.result and self.result.done():
                response = self.result.result()
                path = response.result.path
                xy = [[p.pose.position.x, p.pose.position.y] for p in path.poses]
                if (response.status != 4 or len(xy)<2 or path.header.frame_id != "map"
                        or math.dist(xy[-1], self.goal[:2]) > .3):
                    raise RuntimeError("invalid Nav2 path result")
                if stamp.sec+stamp.nanosec/1e9-self.pose_time > .65:
                    raise RuntimeError("expired localization")
                p = self.pose.pose.position
                publish_result(work, "preview.json", dict(source="nav2_navfn", simulation=True,
                               id=revision(work), points_m=xy, goal=self.goal, amcl=[p.x,p.y],
                               pose_updates=self.pose_count))
                return dict(summary, amcl=[p.x, p.y], pose_updates=self.pose_count,
                            path_points=len(xy), endpoint=xy[-1])
        detail = [self.pose.pose.position, list(self.pose.covariance)[::7]] if self.pose else None
        raise TimeoutError(f"maps={self.map_count}, TF={self.transforms}, poses={self.pose_count}, AMCL={detail}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["mapping", "localization"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--goal", type=float, nargs=3, default=(-2., -1.4, 0.))
    parser.add_argument("--revision")
    args = parser.parse_args()
    if not all(math.isfinite(x) for x in args.goal):
        raise ValueError("invalid goal")
    if args.mode == "localization":
        key = revision(args.work)
        grid = json.loads((args.work/"grid.json").read_text())
        if key != grid["id"] or (args.revision and key != args.revision):
            raise ValueError("map changed, rebuild preview")
    if (os.getenv("ROS_DOMAIN_ID") != "74" or os.getenv("ROS_LOCALHOST_ONLY") != "1"
            or os.getenv("RMW_IMPLEMENTATION") != "rmw_cyclonedds_cpp"
            or os.getenv("CYCLONEDDS_URI") != (
                '<CycloneDDS><Domain><General><AllowMulticast>false</AllowMulticast></General>'
                '<Discovery><ParticipantIndex>auto</ParticipantIndex><Peers><Peer Address="127.0.0.1"/>'
                '</Peers></Discovery></Domain></CycloneDDS>')):
        raise RuntimeError("requires isolated loopback configuration")
    rclpy.init()
    node = Trial(args.mode, args.goal)
    try:
        with services(args.mode, args.work) as children:
            report = node.run(children, args.work)
            print(json.dumps(report), flush=True)
            (args.work / (args.mode+"-report.json")).write_text(json.dumps(report))
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
