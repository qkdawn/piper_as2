"""Planar inertial base, range scans and IMU. No articulated gait or actuator transport."""
from math import atan2, cos, sin, pi, hypot
import mujoco as mj
import numpy as np

from .as2 import CRUISE, HEIGHT, LENGTH, MASS, TURN, WIDTH

# Axis-aligned extents in metres. The mapper and planner receive none of these boxes.
WALLS = [(-3.1, -3.2, 7.1, -3.), (-3.1, 3., 7.1, 3.2),
         (-3.2, -3.2, -3., 3.2), (7., -3.2, 7.2, 3.2),
         (1.68, -1.12, 2.95, .68), (3.56, .38, 4.23, 1.05),
         (-2.4, 1.18, -1.04, 1.92), (-2.35, -2.42, -1.65, -1.08),
         (5.85, 1.02, 7., 1.62), (5.93, -2.14, 7., -1.28)]
SURVEY = [(0., -2.), (5., -2.), (5., 2.), (0., 2.), (0., 0.)]
BINS = 180
STEP = .005
DT = .1


def boxes(walls):
    return "".join(f'<geom type="box" pos="{(x+u)/2} {(y+v)/2} .55" '
                    f'size="{(u-x)/2} {(v-y)/2} .55"/>' for x, y, u, v in walls)


def scene(terrain=None):
    return f"""<mujoco>
      <option timestep="{STEP}" integrator="implicitfast"/>
      <worldbody>
        {boxes(WALLS if terrain is None else terrain.boxes)}
        <body mocap="true" name="crate" pos="{'20 20' if terrain is None else '4000 4000'} .5">
          <geom type="box" size=".34 .34 .5"/>
        </body>
        <body name="base" pos="0 0 {HEIGHT/2}">
          <joint name="x" type="slide" axis="1 0 0"/>
          <joint name="y" type="slide" axis="0 1 0"/>
          <joint name="yaw" type="hinge" axis="0 0 1"/>
          <geom type="box" size="{LENGTH/2} {WIDTH/2} {HEIGHT/2}" mass="{MASS}"/>
          <site name="imu" size=".01"/>
        </body>
      </worldbody>
      <actuator>
        <velocity joint="x" kv="260" forcerange="-60 60"/>
        <velocity joint="y" kv="260" forcerange="-60 60"/>
        <velocity joint="yaw" kv="35" forcerange="-14 14"/>
      </actuator>
      <sensor><velocimeter site="imu"/><gyro site="imu"/><accelerometer site="imu"/></sensor>
    </mujoco>"""


def beams(angles):
    return np.column_stack((np.cos(angles), np.sin(angles), np.zeros_like(angles)))


def ranges(model, data, origin, directions, exclude=-1):
    n = len(directions)
    distances = np.empty(n)
    mj.mj_multiRay(model, data, origin, directions.ravel(), None, True, exclude,
                   np.empty(n, np.int32), distances, None, n, 15.)
    return distances


class Arena:
    def __init__(self, terrain=None):
        self.terrain = terrain
        self.model = mj.MjModel.from_xml_string(scene(terrain))
        self.d = mj.MjData(self.model)
        self.base = self.model.body("base").id
        self.odom = np.zeros(3)
        self.travel = 0.
        self.contacts = 0
        self.crate = None
        self.angles = np.arange(BINS)*2*pi/BINS - pi
        mj.mj_forward(self.model, self.d)

    def obstacle(self, point):
        if point is not None:
            inside = (self.terrain.fits(point,.34) if self.terrain else
                      -2.6 < point[0] < 6.6 and -2.6 < point[1] < 2.6)
            if not inside or hypot(*(point-self.d.qpos[:2])) < 1.1:
                raise ValueError("obstacle too close or outside room")
        self.crate = point
        self.d.mocap_pos[0, :2] = point if point is not None else (4000. if self.terrain else 20.)
        mj.mj_forward(self.model, self.d)

    def scan(self):
        directions = beams(self.angles + self.d.qpos[2])
        distances = ranges(self.model, self.d, self.d.xpos[self.base], directions, self.base)
        distances[(distances < .08) | (distances > 15.)] = 15.
        return distances

    def step(self, command):
        vx, vy, omega = command
        if not np.isfinite(command).all() or hypot(vx, vy)>1.2 or abs(omega)>2.5:
            raise ValueError("invalid simulated twist")
        d = self.d
        if self.terrain and (vx or vy):
            _, (gx,gy) = self.terrain.surface(d.qpos[:2])
            a = d.qpos[2]
            dz = gx*(cos(a)*vx-sin(a)*vy) + gy*(sin(a)*vx+cos(a)*vy)
            scale = hypot(vx,vy)/hypot(vx,vy,dz)
            vx,vy = vx*scale,vy*scale
        for _ in range(round(DT/STEP)):
            a = d.qpos[2]
            d.ctrl[:] = [cos(a)*vx-sin(a)*vy, sin(a)*vx+cos(a)*vy, omega]
            mj.mj_step(self.model, d)
            # Integrate body-frame sensor readings, independent from world qpos.
            u, v, _, _, _, w = d.sensordata[:6]
            h = self.odom[2]
            self.odom += np.array([cos(h)*u-sin(h)*v, sin(h)*u+cos(h)*v, w])*STEP
            self.travel += hypot(u, v)*STEP
            self.contacts += int(d.ncon > 0)
        mj.mj_forward(self.model, d)

    def manual_step(self, command):
        """Roll back a colliding tick without losing the ROS clock or odometry."""
        d = self.d
        pos, odom, travel, contacts = d.qpos.copy(), self.odom.copy(), self.travel, self.contacts
        self.step(command)
        if self.contacts == contacts and not d.ncon:
            return True
        d.qpos[:] = pos
        d.qvel[:] = d.ctrl[:] = d.qacc_warmstart[:] = 0.
        self.odom[:], self.travel, self.contacts = odom, travel, contacts
        mj.mj_forward(self.model, d)
        return False

    def survey(self, waypoints):
        x, y, yaw = self.odom
        while waypoints:
            dx, dy = waypoints[0][0]-x, waypoints[0][1]-y
            distance = hypot(dx, dy)
            if distance > .065:
                angle = atan2(dy, dx)-yaw
                error = atan2(sin(angle), cos(angle))
                speed = min(CRUISE, distance*3.) if abs(error) < .35 else 0.
                return speed, 0., max(-TURN, min(TURN, 3.*error))
            waypoints.pop(0)
        return 0., 0., 0.
