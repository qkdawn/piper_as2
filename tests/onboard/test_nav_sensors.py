"""Measured frame geometry without ROS or a robot."""
import struct
from onboard.mapping.localization import nav_reference as r
from onboard.perception.lidar.nav_jt128 import Decoder, HEADER, TAIL
import importlib.util
from pathlib import Path
import unittest
import numpy as np
spec = importlib.util.spec_from_file_location('nav_sensors',Path(__file__).parents[2]/'onboard/mapping/localization/nav_sensors.py')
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
        clock_spec=importlib.util.spec_from_file_location('nav_clock',Path(__file__).parents[2]/'onboard/perception/lidar/nav_clock.py')
        clock_module=importlib.util.module_from_spec(clock_spec);clock_spec.loader.exec_module(clock_module)
        clock=clock_module.SensorClock()
        def ns(stamp):return stamp[0]*10**9+stamp[1]
        first=clock.translate(82058,700174000,1759217270173437000)
        second=clock.translate(82058,833770000,1759217270179437000)
        self.assertEqual(ns(first),1759217270173437000)
        self.assertEqual(ns(second)-ns(first),133596000)
        self.assertEqual(clock.offset,1759217270173437000-82058700174000)


class GravityReference(unittest.TestCase):
    def test_startup_quality_is_observational(self):
        for mode in ('quiet', 'short', 'gap', 'spin', 'bump', 'bad'):
            ref = r.Reference()
            for i in range(99 if mode == 'short' else 100):
                stamp = i*.005 + (.02 if mode == 'gap' and i >= 50 else 0.)
                a = 1. if mode == 'bump' and i == 20 else 0.
                ref.imu(np.array([a, 9.8, 0.]), [.1 if mode == 'spin' else 0., 0., 0.], stamp)
            if mode == 'bad':
                ref.imu(np.array([np.nan, 0., 0.]), [0., 0., 0.], .5)
            self.assertEqual(ref.quality()['quiet'], mode == 'quiet', mode)
            self.assertTrue(np.isfinite(ref.freeze()).all())

    def test_undefined_gravity_does_not_poison_later_samples(self):
        ref = r.Reference()
        ref.imu(np.zeros(3))
        ref.imu(np.full(3, np.nan))
        self.assertIsNone(ref.freeze())
        ref.imu(np.array([0., 9.8, 0.]))
        self.assertTrue(np.isfinite(ref.freeze()).all())
        self.assertEqual(ref.quality()['invalid'], 2)

    def test_freeze_levels_average_and_ignores_later_motion(self):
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


def packet(seq):
    buf = bytearray(1100)
    buf[:12] = HEADER
    for block in range(2):
        struct.pack_into('<H',buf,12+514*block,4+(seq%450)*80+40*block)
        struct.pack_into('<HB',buf,14+514*block+4*23,911,7)
    sec,us = divmod(round(seq*1e6/4500),1000000)
    TAIL.pack_into(buf,1059,70,1,1,0,0,sec,us,66,seq,0,122,3049,0,-8070,-600,-900,1,2,3)
    return bytes(buf)


class BroadcastTests(unittest.TestCase):
    def test_scan_order_units_and_embedded_imu(self):
        d = Decoder()
        _,v,_ = d.push(packet(0))
        np.testing.assert_allclose(v[:3],np.array([-600,8070,-900])*.000122*9.80665)
        np.testing.assert_allclose(v[3:],np.deg2rad(np.array([2,-1,3])*.03049))
        for j in range(1,901):
            us,v,scan = d.push(packet(j))
        self.assertEqual((us,v,d.frames,d.gaps),(200000,None,1,0))
        self.assertEqual((len(scan),scan.itemsize),(900,26))
        self.assertTrue(np.all(np.diff(scan['timestamp'])>0))
        self.assertEqual(scan['ring'][0],23)
        self.assertEqual(scan['intensity'][0],7)
        self.assertAlmostEqual(np.linalg.norm([scan[k][0] for k in 'xyz']),3.644,places=5)
        self.assertAlmostEqual(np.degrees(np.arctan2(scan['x'][0],scan['y'][0])),79.8833,places=3)

    def test_complete_turn_with_variable_packet_count(self):
        d = Decoder()
        for j in range(899):
            d.push(packet(j))
        data = bytearray(packet(900))
        struct.pack_into('<I',data,1070,899)
        self.assertEqual(len(d.push(data)[2]),898)
        self.assertEqual(d.gaps,0)

    def test_missing_packet_never_stitches_revolutions(self):
        d = Decoder()
        emitted = []
        for j in range(901):
            if j!=126 and d.push(packet(j))[2] is not None:
                emitted.append(j)
        self.assertEqual((emitted,d.gaps),([900],1))
        with self.assertRaises(ValueError):
            d.push(packet(901)[:-1])
