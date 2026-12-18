"""Measured frame geometry without ROS or a robot."""
import importlib.util
from pathlib import Path
import unittest
import numpy as np
spec = importlib.util.spec_from_file_location('nav_sensors',Path(__file__).parents[1]/'onboard/nav_sensors.py')
m = importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class SensorFrames(unittest.TestCase):
    def test_mount_reference_and_omni_body_velocity(self):
        f=m.Frames([.1,0,.4,0,0,0,1])
        first=m.rigid([4,5,1,0,0,0,1])
        pose,v,initial=f.update(first,1000000000)
        np.testing.assert_allclose(pose,[0,0,0],atol=1e-12)
        self.assertIsNone(v);self.assertTrue(initial)
        shifted=first.copy();shifted[1,3]+=.2
        pose,v,initial=f.update(shifted,1100000000)
        np.testing.assert_allclose(pose,[0,.2,0],atol=1e-12)
        np.testing.assert_allclose(v,[0,2,0],atol=1e-12)
        self.assertFalse(initial)
        np.testing.assert_allclose((f.reference @ first)[:3,3],[.1,0,.4],atol=1e-12)
        self.assertIsNone(f.update(shifted,1100000000))

    def test_rotated_start_and_wrapped_yaw(self):
        f=m.Frames([0,0,0,0,0,0,1])
        origin=m.rigid([2,3,0,0,0,np.sin(1.55),np.cos(1.55)])
        f.update(origin,1_000_000_000)
        move=origin.copy();move[:2,3]+=origin[:2,0]*.1
        p,v,_=f.update(move,1_100_000_000)
        np.testing.assert_allclose(p,[.1,0,0],atol=1e-12)
        np.testing.assert_allclose(v,[1,0,0],atol=1e-12)

    def test_invalid_calibration_is_not_assumed_identity(self):
        for p in ([0]*7,[0]*6,[0,0,float('nan'),0,0,0,1]):
            with self.assertRaises(ValueError):m.Frames(p)


class SensorClock(unittest.TestCase):
    def test_shared_constant_integer_offset_preserves_pair_deltas(self):
        clock_spec=importlib.util.spec_from_file_location('nav_clock',Path(__file__).parents[1]/'onboard/nav_clock.py')
        clock_module=importlib.util.module_from_spec(clock_spec);clock_spec.loader.exec_module(clock_module)
        clock=clock_module.SensorClock()
        def ns(stamp):return stamp[0]*10**9+stamp[1]
        first=clock.translate(82058,700174000,1759217270173437000)
        second=clock.translate(82058,833770000,1759217270179437000)
        self.assertEqual(ns(first),1759217270173437000)
        self.assertEqual(ns(second)-ns(first),133596000)
        self.assertEqual(clock.offset,1759217270173437000-82058700174000)


reference_spec=importlib.util.spec_from_file_location('nav_reference',Path(__file__).parents[1]/'onboard/nav_reference.py')
r=importlib.util.module_from_spec(reference_spec);reference_spec.loader.exec_module(r)


class GravityReference(unittest.TestCase):
    def test_same_gravity_math_as_existing_lio_adapter(self):
        import ast
        root=Path(__file__).parents[1]
        tree=ast.parse((root/'ros2_ws/src/as2_localization/as2_localization/lidar3d.py').read_text(encoding='utf8'))
        original=next(v for v in tree.body if isinstance(v,ast.FunctionDef) and v.name=='gravity_frame')
        candidate=next(v for v in ast.parse((root/'onboard/nav_reference.py').read_text()).body if isinstance(v,ast.FunctionDef) and v.name=='gravity_frame')
        self.assertEqual(ast.dump(original),ast.dump(candidate))
        ref=r.Reference()
        self.assertIsNone(ref.freeze())
        for v in ([0,9.8,0],[0,10.,0]):ref.imu(np.array(v))
        matrix=ref.freeze()
        np.testing.assert_allclose(matrix[:3,:3]@[0,1,0],[0,0,1],atol=1e-12)
        ref.imu(np.array([9.8,0,0]))
        self.assertIs(ref.freeze(),matrix)

    def test_quaternion_representation_roundtrip_including_half_turns(self):
        for q in ([0,0,0,1],[1,0,0,0],[0,1,0,0],[0,0,1,0],[.2,.4,.6,.8]):
            matrix=m.rigid([0,0,0,*q])
            rebuilt=m.rigid([0,0,0,*r.quaternion(matrix)])
            np.testing.assert_allclose(rebuilt,matrix,atol=1e-12)

    def test_camera_y_gravity_keeps_vertical_motion_out_of_flat_pose(self):
        level=r.gravity_frame(np.array([0.,9.81,0.]))
        q=r.quaternion(level)
        frames=m.Frames([0,0,0,*q])
        camera=np.eye(4)
        pose,_,_=frames.update(camera,1_000_000_000,level)
        np.testing.assert_allclose(pose,[0,0,0],atol=1e-12)
        camera[2,3]=-.2
        pose,velocity,_=frames.update(camera,1_100_000_000,level)
        np.testing.assert_allclose(pose,[0,.2,0],atol=1e-12)
        np.testing.assert_allclose(velocity,[0,2,0],atol=1e-12)
        camera[1,3]=.2
        pose,velocity,_=frames.update(camera,1_200_000_000,level)
        np.testing.assert_allclose(pose,[0,.2,0],atol=1e-12)
        np.testing.assert_allclose(velocity,[0,0,0],atol=1e-12)
        np.testing.assert_allclose(frames.reference,frames.odom_from_level@level)
