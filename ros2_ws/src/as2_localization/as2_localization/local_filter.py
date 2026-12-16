"""Local benchmark only. One official robot_localization process, no TF broadcaster."""

from collections import deque
import math
import os
from pathlib import Path
import subprocess
import time

import numpy as np
import rclpy
from rclpy.time import Time
from nav_msgs.msg import Odometry
from geometry_msgs.msg import TwistWithCovarianceStamped
from rosgraph_msgs.msg import Clock
import yaml

from .geometry import planar
from .messages import planar_messages


def mask(*indices):
    return [i in indices for i in range(15)]


class LocalFilter:
    def __init__(self, node, mode):
        if mode not in ("lio", "fusion", "slip") or os.getenv("AS2_NAV_BENCH") != "1":
            raise ValueError("EKF requires an isolated trial")
        self.mode = mode
        self.node = node
        self.rng = np.random.default_rng(20261217)
        self.recent = deque(maxlen=2048)
        self.last = None
        self.result = None
        self.child = None
        self.clock = node.create_publisher(Clock, "/bench_filter/clock", 10)
        self.pose = node.create_publisher(Odometry, "/bench_filter/lio", 10)
        self.vel = None
        settings = dict(
            use_sim_time=True,
            frequency=20.0,
            sensor_timeout=0.25,
            two_d_mode=True,
            publish_tf=False,
            world_frame="odom",
            odom_frame="odom",
            base_link_frame="base_footprint",
            odom0="/bench_filter/lio",
            odom0_config=mask(0, 1, 5),
        )
        if mode != "lio":
            self.vel = node.create_publisher(TwistWithCovarianceStamped, "/bench_filter/velocity", 10)
            settings.update(twist0="/bench_filter/velocity", twist0_config=mask(6, 7))
        self.config = node.work / "ekf.yaml"
        self.config.write_text(yaml.safe_dump({"/**": {"ros__parameters": settings}}))
        node.create_subscription(Odometry, "/bench_filter/output", self.receive, 10)

    def receive(self, msg):
        if msg.header.frame_id != "odom" or msg.child_frame_id != "base_footprint":
            raise ValueError("EKF frame mismatch")
        self.result = msg

    def start(self):
        exe = Path(os.environ["CONDA_PREFIX"]) / "lib/robot_localization/ekf_node"
        args = [
            exe,
            "--ros-args",
            "--params-file",
            self.config,
            "-r",
            "__node:=as2_filter",
            "-r",
            "odometry/filtered:=/bench_filter/output",
            "-r",
            "/clock:=/bench_filter/clock",
            "-r",
            "/tf:=/bench_filter/tf",
            "-r",
            "/tf_static:=/bench_filter/tf_static",
        ]
        with (self.node.work / "ekf.log").open("wb") as log:
            self.child = subprocess.Popen(args, stdout=log, stderr=log)
        until = time.monotonic() + 6
        while not (
            self.clock.get_subscription_count()
            and self.pose.get_subscription_count()
            and (self.vel is None or self.vel.get_subscription_count())
            and self.node.count_publishers("/bench_filter/output") == 1
        ):
            # robot_localization creates its inputs only after a nonzero /clock.
            self.clock.publish(Clock(clock=Time(nanoseconds=100_000_000).to_msg()))
            self.check(until)
            rclpy.spin_once(self.node, timeout_sec=0.01)

    def check(self, until):
        if self.child.poll() is not None or time.monotonic() >= until:
            raise RuntimeError("Missing synchronized robot_localization output")

    def update(self, ns, flat, sensor):
        begin = time.monotonic()
        if self.vel is not None and self.last is not None:
            for i in (0, sensor.steps // 2):
                # MuJoCo velocimeter samples taken at the start and middle of
                # the scan. Both arrive at scan completion with original stamps.
                t = round((1.0 + sensor.imu[i, 0]) * 1e9)
                if not self.last < t < ns:
                    raise ValueError("Invalid velocity time")
                v = TwistWithCovarianceStamped()
                v.header.frame_id = "base_footprint"
                v.header.stamp = Time(nanoseconds=t).to_msg()
                speed = sensor.body_velocity[i].copy()
                if self.mode == "slip" and t % 4_000_000_000 < 1_000_000_000:
                    speed *= 1.3
                speed += self.rng.normal(0, 0.08, 2)
                v.twist.twist.linear.x, v.twist.twist.linear.y = map(float, speed)
                v.twist.covariance[0] = v.twist.covariance[7] = 0.08**2
                self.vel.publish(v)
        stamp = Time(nanoseconds=ns).to_msg()
        _, msg = planar_messages(stamp, flat, (0.0, 0.0, 0.0))
        msg.pose.covariance[0] = msg.pose.covariance[7] = 0.03**2
        msg.pose.covariance[35] = 0.02**2
        self.pose.publish(msg)
        # The private clock drains this measurement before advancing Nav2.
        time.sleep(0.002)
        self.clock.publish(Clock(clock=stamp))
        while self.result is None or self.result.header.stamp != stamp:
            self.check(begin + (0.08 if self.last else 2.0))
            rclpy.spin_once(self.node, timeout_sec=0.001)
        self.last = ns
        p = self.result.pose.pose
        q = p.orientation
        twist = self.result.twist.twist
        x, y, a = p.position.x, p.position.y, 2 * math.atan2(q.z, q.w)
        speed = np.array([twist.linear.x, twist.linear.y, twist.angular.z])
        if not np.isfinite([x, y, a, *speed]).all():
            raise ValueError("Invalid EKF measurement")
        self.recent.append(
            [
                ns,
                flat[0, 3],
                flat[1, 3],
                math.atan2(flat[1, 0], flat[0, 0]),
                x,
                y,
                a,
                *speed,
                (time.monotonic() - begin) * 1000,
            ]
        )
        return planar(x, y, a), speed

    def close(self):
        if self.child and self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
