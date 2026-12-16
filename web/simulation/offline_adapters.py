"""SDK boundary contracts. No client construction, mode changes, DDS or CAN setup.

Inject test doubles only for the offline workflow. A future device gateway must
own the session, arming, state/lease watchdog, rate limits and fault handling.
"""
from dataclasses import dataclass
from math import degrees, isfinite, radians
from typing import Protocol

from as2_control import Control, MOVE_LIMITS


class BaseCommandInterface(Protocol):
    def drive(self, velocity): ...
    def stop(self): ...


class ArmCommandInterface(Protocol):
    def position(self, joints_rad): ...


class GripperInterface(Protocol):
    def grip(self, width_m, torque_nm): ...


class RobotStateProvider(Protocol):
    def read(self): ...


class TargetPoseProvider(Protocol):
    def target(self): ...


@dataclass
class AS2Adapter:
    client: object

    def drive(self, velocity):
        values = tuple(map(float, velocity))
        if len(values) != 3 or any(not abs(v) <= cap for v, cap in zip(values, MOVE_LIMITS)):
            self.stop()
            raise ValueError("AS2 twist outside workspace limits")
        Control._invoke(self.client, "Move", *values, timeout=Control.stop_ack_timeout)

    def stop(self):
        Control._invoke(self.client, "StopMove", timeout=Control.stop_ack_timeout)


@dataclass(frozen=True)
class ArmFeedback:
    joints_rad: tuple[float, ...]
    width_m: float
    joint_stamp: float
    gripper_stamp: float


@dataclass
class PiperAdapter:
    client: object

    def position(self, joints_rad):
        # JointCtrl API, in millidegrees. Intersect with the URDF travel.
        limits = ((-2.6179, 2.6179), (0, 3.14), (-2.967, 0), (-1.745, 1.745),
                  (-1.22, 1.22), (-2.09439, 2.09439))
        q = tuple(map(float, joints_rad))
        if len(q) != 6 or any(not lo <= angle <= hi for angle, (lo, hi) in zip(q, limits)):
            raise ValueError("PiPER joint request outside SDK range")
        self.client.JointCtrl(*(round(degrees(angle) * 1000) for angle in q))

    def grip(self, width_m, torque_nm):
        if not 0 <= width_m <= .070 or not 0 <= torque_nm <= 5:
            raise ValueError("PiPER gripper range or torque invalid")
        self.client.GripperCtrl(round(width_m * 1e6), round(torque_nm * 1000), 0x01, 0x00)

    def read(self):
        joints = self.client.GetArmJointMsgs()
        grip = self.client.GetArmGripperMsgs()
        q = tuple(radians(getattr(joints.joint_state, f"joint_{i}") / 1000) for i in range(1, 7))
        width = grip.gripper_state.grippers_angle / 1e6
        stamps = (joints.time_stamp, grip.time_stamp)
        if not all(isfinite(v) for v in (*q, width, *stamps)) or min(stamps) <= 0:
            raise ValueError("PiPER feedback unavailable")
        return ArmFeedback(q, width, *stamps)
