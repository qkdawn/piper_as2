"""Isolated Nav2 feedback loop. Commands arrive exclusively on the supervisor pipe."""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import threading
import time

import numpy as np
import rclpy
from rclpy.action import ActionClient
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from geometry_msgs.msg import Twist
from nav_msgs.msg import OccupancyGrid, Path as RosPath
from nav2_msgs.action import FollowPath
from nav2_msgs.msg import ParticleCloud
from sensor_msgs.msg import Imu
from rosgraph_msgs.msg import Clock

from .arena import Arena, DT, BINS, WALLS, SURVEY, RADIUS, scene
from .experiment import Trial, publish_result, require_isolation, revision, save_map
from .geometry import planar
from .runtime import services
from .tracking import configure

ZERO = (0., 0., 0.)
SCENE = hashlib.sha256(scene().encode()).hexdigest()


def yaw(q):
    return 2*math.atan2(q.z, q.w)


def transform(frame, x, y):
    dx, dy, a = frame
    return [dx + x*math.cos(a)-y*math.sin(a), dy + x*math.sin(a)+y*math.cos(a)]


def emit(**data):
    print("AS2 "+json.dumps(data, allow_nan=False, separators=(",", ":")), flush=True)


def raster(grid):
    m = grid.info
    p = m.origin.position
    # ROS bottom-up signed occupancy, 255 denotes unknown.
    return dict(x=p.x, y=p.y, w=m.width, h=m.height, res=m.resolution,
                cells=base64.b64encode(grid.data.tobytes()).decode("ascii"))


def read_pipe(inbox):
    buf = b""
    try:
        while chunk := os.read(0, 4096):
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                inbox.put(json.loads(line))
    finally:
        inbox.put(dict(op="exit"))


class Mission(Trial):
    def __init__(self, mapping, work):
        super().__init__("mapping" if mapping else "localization", None, frames=[None])
        self.work = work
        self.seed_xy = (0., 0.)
        self.plant = Arena()
        self.imu = self.create_publisher(Imu, "/imu", qos_profile_sensor_data)
        self.tf_pose = None
        self.path_xy, self.local_xy, self.history, self.particles = [], [], [], []
        self.vel, self.received = ZERO, -100
        self.iteration = 0
        self.pending = None
        self.follow = self.follow_handle = self.done = None
        self.dirty = {}
        self.path_msg = None
        self.phase = "mapping" if mapping else "localizing"
        self.note = ""
        self.survey = list(SURVEY)
        self.auto = False
        self.saved_seed = False
        self.replans = 0
        self.manual_until = 0.
        self.gait = "trot"
        self.down = False
        self.latest_ping = 0.
        self.costs = set()
        if not mapping:
            self.tracker = ActionClient(self, FollowPath, "/follow_path")
            self.create_subscription(Twist, "/cmd_vel", self.command, 10)
            self.create_subscription(RosPath, "/lookahead_collision_arc", self.arc, 5)
            self.create_subscription(ParticleCloud, "/particle_cloud", self.cloud, qos_profile_sensor_data)
            for key in ("global", "local"):
                self.create_subscription(OccupancyGrid, f"/{key}_costmap/costmap",
                                         lambda g, k=key:self.layer(k, g), 2)

    def map_update(self, msg):
        super().map_update(msg)
        self.dirty["map"] = raster(msg)

    def layer(self, key, grid):
        self.costs.add(key)
        self.dirty[key] = raster(grid)

    def tf_update(self, msg):
        super().tf_update(msg)
        for t in msg.transforms:
            if (t.header.frame_id, t.child_frame_id) == ("map", "odom"):
                p = t.transform.translation
                self.tf_pose = [p.x, p.y, yaw(t.transform.rotation)]

    def cloud(self, msg):
        self.particles = [[s.pose.position.x, s.pose.position.y] for s in list(msg.particles)[::8]][:120]

    def arc(self, msg):
        self.local_xy = [[p.pose.position.x, p.pose.position.y] for p in msg.poses]

    def command(self, msg):
        if self.phase == "running":
            self.vel = (msg.linear.x, msg.linear.y, msg.angular.z)
            self.received = self.iteration

    def position(self):
        x, y, a = self.plant.odom
        h = self.tf_pose or ZERO
        return [*transform(h, x, y), a+h[2]]

    def advance(self, drive):
        a = self.plant
        if self.phase == "manual":
            if not a.manual_step(drive):
                self.stop("paused" if self.goal else "ready", "已到障碍边界，请换方向")
        else:
            a.step(drive)
        if a.contacts:
            raise RuntimeError("simulation contact, reset required")
        self.iteration += 1
        stamp = Time(nanoseconds=(10+self.iteration)*100_000_000).to_msg()
        self.clock_pub.publish(Clock(clock=stamp))
        self.rays = a.scan()
        s = a.d.sensordata
        imu = Imu()
        imu.header.stamp, imu.header.frame_id = stamp, "base_footprint"
        imu.orientation_covariance[0] = -1.
        imu.angular_velocity.x, imu.angular_velocity.y, imu.angular_velocity.z = map(float, s[3:6])
        imu.linear_acceleration.x, imu.linear_acceleration.y, imu.linear_acceleration.z = map(float, s[6:9])
        self.imu.publish(imu)
        scan = dict(angle_min=-math.pi, angle_max=math.pi-2*math.pi/BINS, angle_increment=2*math.pi/BINS,
                    range_min=.08, range_max=15., ranges=self.rays)
        self.frames[0] = (planar(*a.odom), s[[0, 1, 5]], scan)
        self.publish(0, stamp)
        self.stamp = stamp

    def stop(self, phase, note=""):
        if self.follow_handle and self.done and not self.done.done():
            self.follow_handle.cancel_goal_async()
        self.phase, self.note = phase, note
        self.vel, self.received = ZERO, -100
        self.path_msg = None
        self.auto = False
        self.local_xy = []
        self.sent = self.result = None

    def request_plan(self, goal, auto=False):
        self.down = False
        self.stop("planning")
        self.auto, self.goal = auto, goal
        self.path_xy = []
        self.phase_at = self.iteration
        self.pending = self.iteration+6

    def execute(self):
        if self.path_msg is None or not self.tracker.server_is_ready():
            self.stop("paused", "路径失效，请重新规划")
            return
        req = FollowPath.Goal()
        req.path, req.controller_id, req.goal_checker_id = self.path_msg, "FollowPath", "goal_checker"
        self.follow = self.tracker.send_goal_async(req)
        self.phase = "starting"
        self.phase_at = self.iteration

    def process(self, cmd):
        op = cmd["op"]
        if op == "ping":
            self.latest_ping = time.monotonic()
        elif op == "drive":
            self.stop("manual")
            self.path_xy = []
            self.gait, self.down = cmd["gait"], cmd["down"]
            self.vel = tuple(cmd["velocity"])
            self.manual_until = time.monotonic() + .42
        elif op in ("pause", "cancel"):
            self.stop("paused" if self.goal else "ready")
            if op == "cancel":
                self.goal, self.path_xy, self.phase = None, [], "ready"
        elif op == "plan" and self.phase in ("ready","preview","arrived","paused","blocked"):
            self.replans = 0
            self.request_plan(cmd["goal"])
        elif op == "go" and self.phase == "preview":
            # A fresh owner command starts the same watchdog window as a ping.
            self.latest_ping = time.monotonic()
            self.execute()
        elif op == "resume" and self.goal and self.phase in ("paused","blocked"):
            self.latest_ping = time.monotonic()
            self.request_plan(self.goal, True)
        elif op == "crate" and self.phase in ("preview","running","paused","blocked","ready"):
            try:
                self.plant.obstacle(cmd.get("point"))
            except ValueError:
                self.note = "障碍物距底盘太近或超出场景"
                return
            if self.goal:
                self.replans += 1
                self.request_plan(self.goal, self.phase == "running")
        elif op == "exit":
            return False
        return True

    def update(self):
        if self.phase == "localizing":
            if (self.grid and self.tf_pose and self.pose and self.planner.server_is_ready()
                    and self.tracker.server_is_ready() and len(self.costs)==2 and self.iteration>36):
                self.phase = "ready"
            elif self.iteration > 320:
                raise RuntimeError(f"localization failed: map={self.map_count} amcl={self.pose_count} costs={self.costs}")
        elif self.phase == "planning":
            if self.iteration > self.phase_at+100:
                self.stop("blocked","规划超时")
            elif self.iteration >= self.pending:
                # AMCL publishes sparsely at rest. Require a valid transform and covariance.
                if not self.sent:
                    from nav2_msgs.action import ComputePathToPose
                    req = ComputePathToPose.Goal()
                    req.planner_id = "GridBased"
                    req.goal.header.frame_id = "map"
                    req.goal.header.stamp = self.stamp
                    req.goal.pose.position.x, req.goal.pose.position.y, heading = map(float,self.goal)
                    req.goal.pose.orientation.z = math.sin(heading/2)
                    req.goal.pose.orientation.w = math.cos(heading/2)
                    self.sent = self.planner.send_goal_async(req)
                elif self.sent.done() and not self.result:
                    goal = self.sent.result()
                    if not goal.accepted:
                        self.stop("blocked","规划请求被拒绝")
                    else:
                        self.result = goal.get_result_async()
                elif self.result and self.result.done():
                    resp = self.result.result()
                    msg = resp.result.path
                    pts = [[p.pose.position.x, p.pose.position.y] for p in msg.poses]
                    if resp.status!=4 or msg.header.frame_id!="map" or len(pts)<2 or math.dist(pts[-1],self.goal[:2])>.12:
                        self.stop("blocked","没有可通行路径，请另选目标")
                    else:
                        self.path_msg, self.path_xy, self.phase = msg, pts, "preview"
                        if self.auto:
                            self.execute()
        if self.follow and self.follow.done():
            handle = self.follow.result()
            self.follow = None
            if self.phase != "starting":
                if handle.accepted:
                    handle.cancel_goal_async()
            elif handle.accepted:
                self.follow_handle, self.done = handle, handle.get_result_async()
                self.phase, self.received = "running", self.iteration
            else:
                self.stop("blocked", "控制器拒绝跟踪")
        if self.phase == "running":
            if self.done.done():
                if self.done.result().status == 4:
                    self.stop("braking")
                else:
                    self.stop("blocked","路径跟踪中断，请重新规划")
            elif self.iteration-self.received > 12:
                self.stop("blocked","控制器输出已过期")
        if self.phase == "braking" and np.linalg.norm(self.plant.d.qvel)<.015:
            self.phase = "arrived"
        if self.phase == "starting" and self.iteration-self.phase_at>35:
            self.stop("blocked","跟踪请求超时")
        if self.phase in ("running","starting","planning") and (
                not self.pose or any(not 0 <= self.pose.covariance[i]<.12 for i in (0,7,35))):
            self.stop("blocked","定位不确定，请重新定位")

    def report(self):
        p = self.position()
        if not self.history or math.dist(p[:2], self.history[-1]) > .063:
            self.history.append(p[:2])
        s = self.plant.d.sensordata
        out = dict(phase=self.phase, note=self.note, frame=self.iteration, t=round(self.plant.d.time,2),
                   gait=self.gait, down=self.down, velocity=s[[0,1,5]].tolist(),
                   pose=p, truth=self.plant.d.qpos.tolist(), odom=self.plant.odom.tolist(),
                   speed=math.hypot(*s[:2]), yaw_rate=s[5], acceleration=s[6:9].tolist(),
                   scan=np.round(self.rays,3).tolist(), travel=self.plant.travel, tf=self.tf_pose,
                   path=self.path_xy, arc=self.local_xy, trail=self.history[-600:], cloud=self.particles,
                   crate=self.plant.crate, amcl=self.pose_count, maps=self.map_count, replans=self.replans,
                   contacts=self.plant.contacts, goal=self.goal, cmd=self.vel, walls=WALLS, radius=RADIUS,
                   uncertainty=math.sqrt(max(self.pose.covariance[0],self.pose.covariance[7])) if self.pose else None)
        emit(**out, **self.dirty)
        self.dirty = {}
        return out

    def loop(self, children, inbox, demo, survey_frames):
        begin = time.monotonic()
        surveyed = None
        recording = []
        while True:
            if any(p.poll() is not None for p in children):
                raise RuntimeError("ROS node stopped, inspect arena logs")
            if not demo:
                while not inbox.empty():
                    cmd = inbox.get()
                    if cmd["op"] == "exit":
                        return False
                    if not self.mapping:
                        self.process(cmd)
                if (not self.mapping and time.monotonic()-self.latest_ping > 1.2 and
                        (self.phase in ("starting","running") or self.auto)):
                    self.stop("paused","控制心跳中断")
            drive = ZERO
            if self.mapping:
                if self.iteration>40 and self.grid:
                    drive = self.plant.survey(self.survey)
                if self.iteration>430:
                    raise RuntimeError("survey timeout")
                if not self.survey:
                    surveyed = surveyed or self.iteration
                    if self.iteration>surveyed+18:
                        summary = save_map(self.work,self.grid)
                        publish_result(self.work, "survey.json", dict(summary, scene=SCENE,
                                       id=revision(self.work), scans=self.iteration, travel=self.plant.travel))
                        return True
            elif self.phase == "manual":
                if time.monotonic() > self.manual_until:
                    self.vel = ZERO
                drive = self.vel
                if drive == ZERO and np.linalg.norm(self.plant.d.qvel) < .005:
                    self.stop("paused" if self.goal else "ready")
            elif self.phase == "running" and self.iteration-self.received < 4:
                drive = self.vel
            self.advance(drive)
            fast = self.mapping or self.phase=="localizing" or demo
            deadline = time.monotonic()+(.032 if fast else DT)
            while time.monotonic()<deadline:
                rclpy.spin_once(self, timeout_sec=.003)
            if not self.mapping:
                self.update()
            if not demo or self.iteration%2==0 or self.dirty:
                layers = self.dirty
                frame = self.report()
                if demo:
                    frames = survey_frames if self.mapping else recording
                    frames.append({**layers, **frame})
                if self.phase == "ready":
                    if not self.saved_seed:
                        self.saved_seed = True
                        publish_result(self.work,"seed.json",dict(frame, map=raster(self.grid),
                                       id=revision(self.work),scene=SCENE))
                    if demo:
                        self.request_plan([5.,0.,math.pi/2], True)
                if demo and self.phase in ("arrived","blocked"):
                    heading = self.plant.d.qpos[2]-self.goal[2]
                    if (self.phase!="arrived" or math.dist(self.plant.d.qpos[:2],self.goal[:2])>.28
                            or math.cos(heading)<math.cos(.22) or self.plant.travel<5.1):
                        raise RuntimeError(f"trial failed: {self.phase} {self.note} at {self.position()}")
                    publish_result(self.work,"demo.json",dict(id=revision(self.work), survey=survey_frames,
                                                               frames=recording))
                    return True
            if demo and (self.iteration>750 or time.monotonic()-begin>90):
                raise RuntimeError("demo timeout")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()
    require_isolation()
    work = args.work
    work.mkdir(exist_ok=True)
    inbox = queue.SimpleQueue()
    if not args.demo:
        threading.Thread(target=read_pipe,args=(inbox,),daemon=True).start()
    try:
        previous=json.loads((work/"survey.json").read_text())
        mapped = previous["scene"]==SCENE and previous["id"]==revision(work)
    except (KeyError, ValueError, OSError):
        mapped = False
    survey_frames = []
    rclpy.init()
    try:
        for mapping in ([True,False] if args.rebuild or not mapped else [False]):
            node = Mission(mapping,work)
            try:
                with services(node.mode,work,configure) as children:
                    if not node.loop(children,inbox,args.demo,survey_frames):
                        return
            finally:
                node.destroy_node()
    finally:
        rclpy.try_shutdown()


if __name__=="__main__":
    main()
