"""Isolated Nav2 feedback loop. Commands arrive exclusively on the supervisor pipe."""
import argparse
import base64
from functools import partial
import json
import math
import os
from pathlib import Path
import queue
import tempfile
import threading
import time

import numpy as np
import rclpy
from rclpy.action import ActionClient, ActionServer
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from geometry_msgs.msg import Twist, TwistStamped
from nav_msgs.msg import OccupancyGrid, Path as RosPath
from nav2_msgs.action import FollowPath
from nav2_msgs.msg import ParticleCloud
from sensor_msgs.msg import Imu
from rosgraph_msgs.msg import Clock

from .arena import Arena, DT, BINS, SURVEY
from .arena_scene import SCENE, WALLS
from .as2 import LENGTH, WIDTH, HEIGHT, MASS, RADIUS, SPEED_MAX, STOP_RADIUS, SWEEP_RADIUS
from .experiment import Trial, publish_result, revision, save_map
from .geometry import planar
from .sport import SportModes
from .evaluation import Evaluation
from .mines import Terrain
from .runtime import LYRICAL, isolated_ros, services
from .tracking import configure

if LYRICAL:
    from .patrol import Navigator

ZERO = (0., 0., 0.)


def compatible_map(work, version, expected=None):
    try:
        previous = json.loads((work / "survey.json").read_text())
        return (previous["scene"] == version and previous["id"] == revision(work)
                and (expected is None or previous["id"] == expected))
    except (KeyError, TypeError, ValueError, OSError):
        return False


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
    try:
        with open(0, "rb", closefd=False) as pipe:
            for line in pipe:
                inbox.put(json.loads(line))
    finally:
        inbox.put(dict(op="exit"))


class Mission(Trial):
    def __init__(self, mode, work, terrain=None, plant=None, sport=None):
        use_lio = False
        if LYRICAL and mode in ("survey", "rebuild"):
            backend = os.getenv("AS2_MAPPING", "fastlio")
            if backend not in ("fastlio", "legacy"):
                raise ValueError("Unknown AS2_MAPPING backend")
            use_lio = backend == "fastlio"
        elif mode == "localization":
            from .lio_map import TAG
            use_lio = (work/"room.yaml").read_text().startswith(TAG)
            meta = json.loads((work/"survey.json").read_text())
            if (use_lio != (meta.get("algorithm") == "FAST-LIO2")
                    or use_lio != (work/"fastlio.pcd").is_file() or (use_lio and not LYRICAL)):
                raise ValueError("Inconsistent or unsupported cloud map")
        super().__init__("mapping" if mode in ("survey", "rebuild") else mode, None,
                         frames=[None], external_localization=use_lio)
        self.work = work
        self.plant = plant if plant is not None else Arena(terrain)
        self.terrain = terrain
        self.lio = self.handoff = None
        if use_lio:
            from .lio_bridge import FastLio
            self.plant.enable_lidar3d()
            self.lio = FastLio(self)
        else:
            self.plant.lidar3d = None
        self.seed_pose = None if self.lio else tuple(map(float, self.plant.odom))
        self.reseed_at = None
        self.version = terrain.version if terrain else SCENE
        self.map_id = revision(work) if self.mode == "localization" else None
        self.imu = self.create_publisher(Imu, "/imu", qos_profile_sensor_data)
        self.tf_pose = None
        self.path_xy, self.local_xy, self.history, self.particles = [], [], [], []
        self.vel, self.received = ZERO, -100
        self.iteration = self.first_tick = round(self.plant.d.time / DT)
        self.first_travel = self.plant.travel
        self.next_release = None
        self.released = None
        self.pacing_ms = 0.
        self.clock_waiters = []
        self.pending = None
        self.follow = self.follow_handle = self.done = None
        self.cancel_sent = False
        self.navigator = None
        self.clear_task()
        self.nav_params = {}
        self.candidates = []
        self.preview = None
        self.dirty = {}
        self.path_msg = None
        self.phase = "localizing" if self.mode == "localization" else self.mode
        # Nav2 lifecycle work runs on the host clock. It can lag accelerated
        # simulator ticks, particularly when software WebGL shares the CPU.
        self.startup_deadline = time.monotonic()+45
        self.survey_ticks = 0
        self.survey_paused = False
        self.note = ""
        self.survey = list(terrain.survey if terrain else SURVEY) if mode == "rebuild" else []
        self.manual_mapping = mode == "survey"
        self.saving = False
        self.auto = False
        self.saved_seed = False
        self.manual_until = 0.
        self.sport = sport or SportModes()
        self.down = False
        self.latest_ping = 0.
        self.costs = set()
        self.global_grid = None
        if self.mode == "localization":
            if LYRICAL:
                self.navigator = Navigator(self)
                for stage in ("nav", "smoothed"):
                    self.create_subscription(TwistStamped, "/cmd_vel_"+stage,
                                             partial(self.measure, stage), 20)
                self.create_subscription(RosPath, "/plan", self.new_plan, 5)
            else:
                self.tracker = ActionClient(self, FollowPath, "/follow_path")
                self.create_subscription(RosPath, "/lookahead_collision_arc", self.arc, 5)
            self.create_subscription(TwistStamped if LYRICAL else Twist, "/cmd_vel", self.command, 10)
            if not self.lio:
                self.create_subscription(ParticleCloud, "/particle_cloud", self.cloud, qos_profile_sensor_data)
            for key in ("global", "local"):
                self.create_subscription(OccupancyGrid, f"/{key}_costmap/costmap",
                                         lambda g, k=key:self.layer(k, g), 2)

    def destroy_node(self):
        # Action clients are waitables, not ordinary ROS clients. Drop their
        # handles before the next phase claims the same node and logger.
        for item in list(self.waitables):
            if isinstance(item, (ActionClient, ActionServer)):
                item.destroy()
        super().destroy_node()

    def map_update(self, msg):
        super().map_update(msg)
        self.dirty["map"] = raster(msg)

    def layer(self, key, grid):
        if key == "global":
            self.global_grid = grid
        self.costs.add(key)
        self.dirty[key] = raster(grid)

    def tf_update(self, msg):
        super().tf_update(msg)
        for t in msg.transforms:
            if not self.lio and (t.header.frame_id, t.child_frame_id) == ("map", "odom"):
                p = t.transform.translation
                self.tf_pose = [p.x, p.y, yaw(t.transform.rotation)]

    def cloud(self, msg):
        self.particles = [[s.pose.position.x, s.pose.position.y] for s in list(msg.particles)[::8]][:120]

    def arc(self, msg):
        self.local_xy = [[p.pose.position.x, p.pose.position.y] for p in msg.poses]

    def new_plan(self, msg):
        if self.phase == "running" and msg.header.frame_id == "map" and len(msg.poses) > 1:
            self.path_xy = [[p.pose.position.x, p.pose.position.y] for p in msg.poses]

    def measure(self, stage, msg):
        if self.evaluation and self.phase in ("starting", "running", "braking"):
            v = msg.twist
            self.evaluation.record(self.plant.d.time, stage, (v.linear.x, v.linear.y, v.angular.z))

    def command(self, msg):
        if LYRICAL:
            self.measure("monitor", msg)
        if self.phase == "running":
            if LYRICAL:
                msg = msg.twist
            self.vel = (msg.linear.x, msg.linear.y, msg.angular.z)
            self.received = self.iteration

    def position(self):
        x, y, a = self.lio.odom if self.lio else self.plant.odom
        h = self.tf_pose or ZERO
        return [*transform(h, x, y), a+h[2]]

    def spin_to(self, deadline):
        while (left := deadline - time.monotonic()) > 0:
            rclpy.spin_once(self, timeout_sec=min(.005, left))

    def pace(self):
        # Anchor consecutive publications to the monotonic clock. Charge sensor
        # and registration time to this tick instead of sleeping a full DT again.
        begin = time.monotonic()
        if self.next_release is None or begin-self.next_release >= DT:
            self.next_release = begin
        self.spin_to(self.next_release)
        self.released = time.monotonic()
        self.pacing_ms = (self.released-begin)*1000.
        self.next_release += DT

    async def path_window(self):
        # ValidatePath and the first MPPI call run in other processes. Leave
        # half a period for that handoff so it doesn't straddle a /clock step.
        # Yield to the executor, never block sensor or velocity callbacks.
        if self.next_release is not None and self.next_release - time.monotonic() < DT / 2:
            await self.next_clock()

    async def next_clock(self):
        ready = self.executor.create_future()
        self.clock_waiters.append(ready)
        await ready

    def advance(self, drive):
        a = self.plant
        if self.mapping or self.phase in ("manual", "unmapped"):
            if not a.manual_step(drive):
                self.vel = ZERO
                self.note = "已到障碍边界，请换方向"
                if self.phase == "manual":
                    self.stop("paused" if self.goal else "ready", self.note)
                elif self.mapping and not self.manual_mapping:
                    self.survey_paused = True
                    self.note = "自动扫描路线受阻，请结束采集或调整起点"
        else:
            a.step(drive)
        if a.contacts:
            if self.evaluation:
                self.stop("blocked", "仿真发生碰撞，需重置")
                self.report()
            raise RuntimeError("simulation contact, reset required")
        self.iteration += 1
        stamp = Time(nanoseconds=(10+self.iteration)*100_000_000).to_msg()
        s = a.d.sensordata
        self.stamp = stamp
        if self.lio:
            frame = self.lio.tick(a.lidar3d, stamp, BINS)
            if frame is None:
                self.rays = np.full(BINS, 15.)
                return
            # Advance Nav2 to the actual end of the deskewed scan. Advancing
            # ahead of TF blocks Collision Monitor on a future lookup.
            stamp = Time(nanoseconds=self.lio.last).to_msg()
            if self.mode == "localization" and self.phase != "localizing":
                self.pace()
            else:
                self.next_release = self.released = None
            if self.lio.correction is not None:
                self.lio.publish_tf(stamp)
            self.frames[0] = frame
            self.rays = np.minimum(frame[2]["ranges"], 15.)
        else:
            self.legacy_sensors(stamp, s)
        if self.lio:
            self.publish(0, stamp)
        self.clock_pub.publish(Clock(clock=stamp))
        while self.clock_waiters:
            ready = self.clock_waiters.pop()
            if not ready.done():
                ready.set_result(None)
        self.stamp = stamp
        if self.evaluation and self.phase not in ("arrived", "blocked"):
            self.evaluation.sample(a.d.time, s[[0, 1, 5]].tolist(), self.position(),
                                   self.path_xy if self.phase == "running" else None, self.rays, RADIUS)
        if not self.lio:
            self.publish(0, stamp)

    def legacy_sensors(self, stamp, s):
        a = self.plant
        self.rays = a.scan()
        imu = Imu()
        imu.header.stamp, imu.header.frame_id = stamp, "base_footprint"
        imu.orientation_covariance[0] = -1.
        imu.angular_velocity.x, imu.angular_velocity.y, imu.angular_velocity.z = map(float, s[3:6])
        imu.linear_acceleration.x, imu.linear_acceleration.y, imu.linear_acceleration.z = map(float, s[6:9])
        self.imu.publish(imu)
        scan = dict(angle_min=-math.pi, angle_max=math.pi-2*math.pi/BINS, angle_increment=2*math.pi/BINS,
                    range_min=.08, range_max=15., ranges=self.rays)
        self.frames[0] = (planar(*a.odom), s[[0, 1, 5]], scan)

    def stop(self, phase, note=""):
        self.phase, self.note = phase, note
        self.vel, self.received = ZERO, -100
        self.candidates = []
        self.preview = self.path_msg = None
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
        if self.waypoints:
            self.preview = self.navigator.preview()
        elif self.auto_yaw:
            self.preview = self.navigator.resolve_headings()

    def execute(self):
        if self.path_msg is None or not self.ready():
            self.stop("paused", "路径失效，请重新规划")
            return
        if self.navigator:
            self.follow = self.navigator.execute()
        else:
            req = FollowPath.Goal()
            req.path, req.controller_id, req.goal_checker_id = self.path_msg, "FollowPath", "goal_checker"
            self.follow = self.tracker.send_goal_async(req)
        if not self.evaluation:
            self.evaluation = Evaluation(self.plant.d.time, self.plant.d.sensordata[[0, 1, 5]].tolist())
            if hasattr(self, "timing_hz"):
                self.evaluation.attach_timing(self.controller_log, self.timing_hz)
        self.phase = "starting"
        self.phase_at = self.iteration

    def ready(self):
        return self.navigator.ready() if self.navigator else self.tracker.server_is_ready()

    def clear_task(self):
        self.evaluation = None
        self.waypoints, self.route_ids, self.completed = [], [], 0
        self.loop_number = self.loops = 1
        self.auto_yaw = []
        self.goal, self.path_xy, self.replans = None, [], 0

    def relocalize(self):
        if self.phase not in ("ready", "arrived", "paused", "blocked", "preview") or not self.stationary():
            return
        if self.phase not in ("paused", "blocked"):
            self.clear_task()
        self.stop("localizing", "正在重新定位")
        # The map and integrated odometry share their spawn pose.
        # Re-seed AMCL here, without resetting the plant or using ground truth.
        if self.lio:
            self.lio.correction = None
        else:
            self.seed_pose = tuple(map(float, self.plant.odom))
        self.seeded = False
        self.pose = self.tf_pose = self.last_scan = None
        self.path_xy, self.particles = [], []
        self.reseed_at = self.iteration
        self.startup_deadline = time.monotonic()+15

    def stationary(self):
        s = self.plant.d.sensordata
        return math.hypot(*s[:2]) < .02 and abs(s[5]) < .02

    def has_localization(self):
        return (self.mode == "localization" and self.phase != "localizing" and self.reseed_at is None
                and self.grid is not None and self.tf_pose is not None and self.pose is not None
                and (self.lio.correction is not None if self.lio else
                       all(0 <= self.pose.covariance[i] < .12 for i in (0, 7, 35))))

    def process(self, cmd):
        op = cmd["op"]
        if op in ("SwitchGait", "SpeedLevel"):
            manual = self.manual_mapping and not self.saving and self.grid is not None
            allowed = (manual or self.phase in ("ready", "arrived", "paused", "unmapped"))
            self.sport.configure(cmd, allowed and not self.down and self.vel == ZERO and self.stationary())
            return
        if op in ("survey", "rebuild", "load_map"):
            if self.phase not in ("ready", "arrived", "unmapped") or self.vel != ZERO or not self.stationary():
                self.note = "请先停止移动并结束当前任务"
                self.dirty["switchRejected"] = True
                return
            if op == "load_map":
                if not cmd.get("id") or not compatible_map(self.work, self.version, cmd["id"]):
                    self.note = "地图版本与场景不匹配"
                    self.dirty["switchRejected"] = True
                    return
                return "localization"
            return op
        if self.mapping and op == "save_map" and self.grid:
            self.vel, self.saving, self.note = ZERO, True, "正在停车并生成地图"
            return
        if self.mapping and not self.manual_mapping:
            if op in ("pause", "resume") and not self.saving:
                self.survey_paused = op == "pause"
                self.note = "自动扫描已暂停" if self.survey_paused else ""
            return
        if self.manual_mapping or self.phase == "unmapped":
            if op == "pause":
                self.vel = ZERO
            elif op == "drive" and not self.saving and (not self.mapping or self.grid):
                self.vel = self.sport.move(cmd["velocity"])
                self.down = cmd.get("down", False)
                self.manual_until, self.note = time.monotonic()+.42, ""
            return
        if op == "ping":
            self.latest_ping = time.monotonic()
        elif self.phase == "localizing":
            return
        elif op == "relocalize":
            self.relocalize()
        elif op in ("plan", "patrol", "go", "resume") and not self.has_localization():
            self.note = "请先完成定位"
        elif op == "drive":
            if self.phase != "manual" and (self.phase not in ("ready", "arrived", "paused") or not self.stationary()):
                return
            if self.phase == "arrived":
                self.clear_task()
            self.stop("manual")
            self.path_xy = []
            self.down = cmd["down"]
            self.vel = self.sport.move(cmd["velocity"])
            self.manual_until = time.monotonic() + .42
        elif op == "cancel":
            self.clear_task()
            self.stop("ready")
        elif op == "pause" and self.phase not in ("arrived", "braking"):
            self.stop("paused" if self.goal else "ready")
        elif (op == "plan" or (op == "patrol" and self.navigator)) and self.phase in (
                "ready","preview","arrived","paused","blocked"):
            self.clear_task()
            if self.navigator:
                self.navigator.show_candidates(cmd.get("candidates") is True)
            if op == "patrol":
                self.loops = cmd.get("loops", 1)
                self.auto_yaw = [p[2] is None for p in cmd["waypoints"]]
                self.waypoints = [[x, y, a if a is not None else 0.] for x, y, a in cmd["waypoints"]]
            if op == "plan" and cmd["goal"][2] is None:
                if not self.navigator:
                    self.stop("blocked", "自动朝向需要 Lyrical")
                    return
                self.auto_yaw = [True]
                self.request_plan([*cmd["goal"][:2], 0.])
            else:
                self.request_plan(self.waypoints[0] if self.waypoints else cmd["goal"])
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

    def update(self):
        if self.phase == "localizing":
            if (self.grid and self.tf_pose and self.pose and self.planner.server_is_ready()
                    and self.ready() and len(self.costs)==2 and self.iteration-self.first_tick>36
                    and (self.reseed_at is None or (self.seeded and self.pose_time >= self.seed_time
                                                   and self.iteration >= self.reseed_at+10))):
                self.phase = "paused" if self.goal else "ready"
                self.note = "重新定位完成" if self.reseed_at is not None else ""
                self.reseed_at = None
            elif time.monotonic() > self.startup_deadline:
                if self.reseed_at is None:
                    raise RuntimeError(f"localization failed: map={self.map_count} matches={self.pose_count} costs={self.costs}")
                self.stop("blocked", "未收到新的定位结果，请重新定位")
        elif self.phase == "planning":
            if self.iteration > self.phase_at+100:
                self.stop("blocked","规划超时")
            elif self.iteration >= self.pending and self.follow is None and (not self.done or self.done.done()):
                try:
                    preview = next(self.preview) if self.preview else self.path(self.stamp, .12)
                except ValueError as error:
                    self.stop("blocked", str(error))
                else:
                    if preview:
                        self.path_msg, self.path_xy = preview
                        if self.lio and not self.waypoints:
                            from .clearance import refine
                            try:
                                self.path_xy = refine(self.path_msg, self.global_grid)
                            except ValueError as error:
                                self.stop("blocked", str(error))
                                return
                        self.phase = "preview"
                        if self.auto:
                            self.execute()
        if self.follow and self.follow.done():
            handle = self.follow.result()
            self.follow = None
            if handle.accepted:
                self.follow_handle, self.done = handle, handle.get_result_async()
                self.cancel_sent = False
                if self.phase == "starting":
                    self.phase, self.received = "running", self.iteration
            elif self.phase == "starting":
                self.stop("blocked", "控制器拒绝跟踪")
        if self.phase == "running":
            if self.done.done():
                response = self.done.result()
                if (response.status == 4 and not getattr(response.result, "error_code", 0)
                        and not (self.waypoints and response.result.missed_waypoints)):
                    if self.navigator and not self.navigator.accepted_station(-1):
                        return
                    if self.loop_number < self.loops:
                        # Each lap gets its own Nav2 route graph and Smac preview
                        # from the current pose. Station indices remain lap-local.
                        self.loop_number += 1
                        self.completed, self.route_ids = 0, []
                        self.request_plan(self.waypoints[0], True)
                    else:
                        self.completed = len(self.waypoints)
                        if self.waypoints:
                            self.goal = self.waypoints[-1]
                        self.stop("braking")
                else:
                    self.stop("blocked","路径跟踪中断，请重新规划")
            elif self.iteration-self.received > 12:
                zone = self.navigator.monitor_stop if self.navigator else None
                self.stop("blocked", f"碰撞监控已停车（{zone}），最终速度指令已过期" if zone else "控制器输出已过期")
        if self.phase == "braking" and np.linalg.norm(self.plant.d.qvel)<.015:
            self.phase = "arrived"
        if self.phase == "starting" and self.iteration-self.phase_at>35:
            self.stop("blocked","跟踪请求超时")
        if self.phase in ("running","starting","planning","preview") and not self.has_localization():
            self.stop("blocked","定位不确定，请重新定位")
        if self.phase != "running" and self.done and not self.done.done():
            if self.navigator and self.navigator.following:
                self.navigator.stop_station()
            elif not self.cancel_sent:
                self.follow_handle.cancel_goal_async()
                self.cancel_sent = True

    def report(self):
        p = self.position()
        if self.phase != "localizing" and (not self.history or math.dist(p[:2], self.history[-1]) > .063):
            self.history.append(p[:2])
        s = self.plant.d.sensordata
        out = dict(phase=self.phase, note=self.note, frame=self.iteration, t=round(self.plant.d.time,2),
                   sceneVersion=self.version, localized=self.has_localization(), saving=self.saving,
                   manualMapping=self.manual_mapping and not self.saving,
                   autoSurvey=self.mapping and not self.manual_mapping, surveyPaused=self.survey_paused,
                   gait=self.sport.GAITS[self.sport.gait], sport=self.sport.state(self.down),
                   down=self.down, velocity=s[[0,1,5]].tolist(),
                   pose=p, truth=self.plant.d.qpos.tolist(), odom=list(self.lio.odom) if self.lio else self.plant.odom.tolist(),
                   localization=("FAST-LIO2 + ICP" if self.lio else "SLAM Toolbox" if self.mapping
                                 else "AMCL" if self.mode == "localization" else ""),
                   speed=math.hypot(*s[:2]), yaw_rate=s[5], acceleration=s[6:9].tolist(),
                   scan=np.round(self.rays,3).tolist(), travel=self.plant.travel, tf=self.tf_pose,
                   path=self.path_xy, arc=self.local_xy, candidates=self.candidates, trail=self.history[-600:], cloud=self.particles,
                   crate=self.plant.crate, amcl=0 if self.lio else self.pose_count, registrations=self.lio.matches if self.lio else 0, maps=self.map_count, replans=self.replans,
                   contacts=self.plant.contacts, goal=self.goal, cmd=self.vel, walls=[] if self.terrain else WALLS, radius=RADIUS,
                   body=dict(length=LENGTH, width=WIDTH, height=HEIGHT, mass=MASS, speed_max=SPEED_MAX),
                   auto_yaw=self.auto_yaw, stopZone=STOP_RADIUS if self.navigator else None,
                   sweepRadius=SWEEP_RADIUS, navParams=self.nav_params,
                   waypoints=self.waypoints, loop=self.loop_number, loops=self.loops, route_ids=self.route_ids,
                   completed=(self.loop_number-1)*len(self.waypoints)+self.completed,
                   waypoint_index=min(self.completed, len(self.waypoints)-1) if self.waypoints else 0,
                   uncertainty=math.sqrt(max(self.pose.covariance[0],self.pose.covariance[7])) if self.pose and not self.lio else None)
        out.update(self.evaluation.report(p, self.goal, self.plant.contacts) if self.evaluation else
                   dict(evaluation=None, commandCount=0, commands=[]))
        if out["evaluation"] and self.auto_yaw and self.auto_yaw[min(self.completed, len(self.auto_yaw)-1)]:
            out["evaluation"]["yawErrorRad"] = None
        if self.map_id:
            out["id"] = self.map_id
        if self.terrain:
            z, slope = self.terrain.surface(self.plant.d.qpos[:2])
            out.update(scene=self.terrain.key,ground=z,slope=slope,lidarHeight=HEIGHT/2)
        emit(**out, **self.dirty)
        self.dirty = {}
        return out

    def finish_survey(self, demo):
        # Build a complete candidate before touching the compatible working map.
        # Publish its manifest last so readers can reject interrupted writes.
        with tempfile.TemporaryDirectory(dir=self.work) as folder:
            stage = Path(folder)
            sha = None
            extra = []
            if self.lio:
                from .lio_map import save_cloud, PCD
                xyz = self.lio.map.cloud()
                sha = save_cloud(stage, xyz)
                extra.append(PCD)
            summary = save_map(stage, self.grid, cloud_sha=sha)
            if self.lio:
                summary.update(algorithm="FAST-LIO2", points=len(xyz), odometryFrames=self.lio.iteration)
            publish_result(stage, "survey.json", dict(summary, scene=self.version, id=revision(stage),
                           scans=self.iteration-self.first_tick, travel=self.plant.travel-self.first_travel,
                           draft=not demo))
            if not self.lio and (self.work/"fastlio.pcd").exists():
                # The interactive supervisor archives the active version first.
                # Direct runs keep the original cloud for recovery as well.
                previous = revision(self.work)
                (self.work/"fastlio.pcd").replace(self.work/f"{previous}.pcd")
            for name in (*extra, "room.pgm", "room.yaml", "grid.json", "survey.json"):
                (stage / name).replace(self.work / name)

        if self.lio and self.stationary():
            from .lio_map import SurveyHandoff
            self.handoff = SurveyHandoff(self.plant, self.version, revision(self.work), self.lio.odom)

    def resume_survey(self, handoff):
        if self.lio and handoff and self.mode == "localization":
            self.lio.continuity = handoff.consume(self.plant, self.version, self.map_id, self.stationary())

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
                        return
                    next_mode = self.process(cmd)
                    if next_mode:
                        return next_mode
                if (not self.mapping and time.monotonic()-self.latest_ping > 1.2 and
                        (self.phase in ("starting","running") or self.auto)):
                    self.stop("paused","控制心跳中断")
            drive = ZERO
            if self.phase in ("manual", "unmapped") or self.manual_mapping:
                if time.monotonic() > self.manual_until:
                    self.vel = ZERO
                drive = self.vel
                if self.phase == "manual" and drive == ZERO and np.linalg.norm(self.plant.d.qvel) < .005:
                    self.stop("paused" if self.goal else "ready")
            if self.mapping:
                if not self.grid and time.monotonic() > self.startup_deadline:
                    raise RuntimeError("SLAM did not publish a map")
                if self.manual_mapping or self.saving:
                    complete = self.saving and np.linalg.norm(self.plant.d.qvel)<.005
                elif self.survey_paused:
                    # Keep the clock and stationary scans alive without advancing
                    # the script, consuming its travel budget or saving on pause.
                    surveyed = None
                    complete = False
                else:
                    if self.iteration-self.first_tick>40 and self.grid:
                        self.survey_ticks += 1
                        drive = self.plant.survey(self.survey, self.lio.odom if self.lio else None)
                    if self.survey_ticks > 650:
                        raise RuntimeError("survey timeout")
                    complete = not self.survey
                if complete:
                    surveyed = surveyed or self.iteration
                    if self.iteration>surveyed+18:
                        try:
                            self.finish_survey(demo)
                        except ValueError:
                            if demo:
                                raise
                            surveyed, self.saving = None, False
                            self.survey_paused = not self.manual_mapping
                            self.note = "观测不足，请继续扫描后再保存"
                            continue
                        return "localization"
            elif self.phase == "running" and self.iteration-self.received < 4:
                drive = self.vel
            self.advance(drive)
            fast = (self.mapping and not self.manual_mapping and not self.survey_paused) or self.phase=="localizing" or (demo and not LYRICAL)
            if self.released is not None:
                self.spin_to(self.released+.030)
            else:
                self.spin_to(time.monotonic()+(.032 if fast else .064 if demo else DT))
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
                                       id=revision(self.work),scene=self.terrain.key if self.terrain else SCENE))
                    if demo:
                        self.request_plan(self.terrain.goal if self.terrain else [5.,0.,math.pi/2], True)
                if demo and self.phase in ("arrived","blocked"):
                    heading = self.plant.d.qpos[2]-self.goal[2]
                    if (self.phase!="arrived" or math.dist(self.plant.d.qpos[:2],self.goal[:2])>.28
                            or math.cos(heading)<math.cos(.22)
                            or self.plant.travel < (math.hypot(*self.goal[:2])-.3 if self.terrain else 5.1)):
                        raise RuntimeError(f"trial failed: {self.phase} {self.note} at {self.position()}")
                    publish_result(self.work,"demo.json",dict(id=revision(self.work), survey=survey_frames,
                                                               frames=recording, sceneVersion=self.version))
                    return
            if demo and time.monotonic()-begin>90:
                raise RuntimeError("demo timeout")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--scene", default="arena")
    parser.add_argument("--version")
    parser.add_argument("--manual-survey", action="store_true")
    parser.add_argument("--no-prior", action="store_true", help="Start with odometry even when a map exists")
    args = parser.parse_args()
    if args.demo and (args.manual_survey or args.no_prior):
        parser.error("Demo requires automatic mapping or a compatible prior")
    with isolated_ros():
        run(args)


def run(args):
    work = args.work
    terrain = Terrain(args.scene, args.version) if args.scene != "arena" else None
    if terrain:
        work = work.parent/"mines"/terrain.key
    work.mkdir(parents=True, exist_ok=True)
    inbox = queue.SimpleQueue()
    if not args.demo:
        threading.Thread(target=read_pipe,args=(inbox,),daemon=True).start()
    if args.manual_survey:
        mode = "survey"
    elif args.rebuild:
        mode = "rebuild"
    elif not args.no_prior and compatible_map(work, terrain.version if terrain else SCENE):
        mode = "localization"
    else:
        mode = "rebuild" if args.demo else "unmapped"

    # Repeated parallel tunnel walls alias longitudinal scan matches. In the
    # simulated mines, project scans using the plant's integrated sensor odometry.
    setup = partial(configure, use_scan_matching=terrain is None)

    # Switch only the ROS services. Interactive sessions keep their MuJoCo
    # state, measured odometry, clock and trail. Demos use a fresh start pose.
    plant = None
    sport = SportModes()
    survey_frames, history = [], []
    handoff = None
    while mode:
        node = Mission(mode, work, terrain, plant, sport)
        node.resume_survey(handoff)
        if not args.demo:
            node.history = history
            plant = node.plant
        with services(node, work, partial(setup, diagnostics=node.nav_params)) as children:
            mode = node.loop(children, inbox, args.demo, survey_frames)
            handoff = node.handoff


if __name__=="__main__":
    main()
