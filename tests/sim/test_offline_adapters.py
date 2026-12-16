import sys
import unittest
from math import pi
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from as2_control import ControlError
from simulation.offline_adapters import AS2Adapter, PiperAdapter


class OfflineAdapters(unittest.TestCase):
    def test_twist_and_stop(self):
        client = Mock()
        client.Move.return_value = client.StopMove.return_value = 0
        base = AS2Adapter(client)
        base.drive([.1, -.2, .05])
        client.Move.assert_called_once_with(.1, -.2, .05)
        with self.assertRaises(ValueError):
            base.drive([0, float("nan"), 0])
        client.StopMove.assert_called_once_with()
        client.StopMove.return_value = 1
        with self.assertRaises(ControlError):
            base.stop()

    def test_position_width_feedback(self):
        client = Mock()
        arm = PiperAdapter(client)
        arm.position([0, pi/2, -pi/2, 0, 0, 0])
        client.JointCtrl.assert_called_once_with(0, 90000, -90000, 0, 0, 0)
        arm.grip(.042, .25)
        client.GripperCtrl.assert_called_once_with(42000, 250, 1, 0)
        for width in [-.001, .071, float("nan")]:
            with self.assertRaises(ValueError):
                arm.grip(width, .25)
        with self.assertRaises(ValueError):
            arm.position([0, 0, .1, 0, 0, 0])
        joints = client.GetArmJointMsgs.return_value
        grip = client.GetArmGripperMsgs.return_value
        for i, value in enumerate(client.JointCtrl.call_args.args, 1):
            setattr(joints.joint_state, f"joint_{i}", value)
        grip.gripper_state.grippers_angle = 42000
        joints.time_stamp = grip.time_stamp = 1.
        state = arm.read()
        self.assertAlmostEqual(state.joints_rad[2], -pi/2)
        self.assertAlmostEqual(state.width_m, .042)
        joints.time_stamp = 0.
        with self.assertRaises(ValueError):
            arm.read()
