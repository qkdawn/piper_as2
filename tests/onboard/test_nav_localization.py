"""Measured registration orchestration, without ROS, sockets or a robot."""
import json
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path
import sys
import unittest
import numpy as np
sys.path.append(str(Path(__file__).resolve().parents[2]/'onboard/mapping/localization'))
import nav_calibration as calibration
from nav_localization import Registration,planar,matching_map,registration_min_z

class Solver:
    score=.9
    alternative=None
    alternative_pose=None
    def __init__(self):self.calls=[];self.result=(3.,4.,.2)
    def locate(self,points,prior,**kw):
        self.calls.append((points.copy(),prior,kw))
        return self.result

class Localization(unittest.TestCase):
    def finish(self,r):
        if r.future:r.future.result(timeout=2)
        r.poll()
    def test_global_initialization_and_tracking_use_existing_cadence(self):
        solver=Solver();r=Registration(solver,{})
        try:
            raw=planar(1,2,.4)
            for i in range(1,7):
                r.observe(raw,np.ones((4,3)));self.finish(r)
            self.assertEqual(len(solver.calls),2)
            self.assertIsNone(solver.calls[0][1])
            self.assertTrue(solver.calls[0][2]['dense'])
            np.testing.assert_allclose(solver.calls[1][1],[3,4,.2],atol=1e-8)
            solver.result=None
            for i in range(24):r.observe(raw,np.ones((4,3)));self.finish(r)
            self.assertIsNone(r.correction)
        finally:r.close()
    def test_stationary_seed_requires_a_match_and_is_not_reused(self):
        solver = Solver()
        solver.result = None
        seed = [1., 2., .1]
        r = Registration(solver, {}, global_frames=2, startup_prior=seed)
        try:
            for _ in range(2):
                r.observe(np.eye(4), np.ones((4,3)))
                self.finish(r)
            self.assertEqual(solver.calls[0][1], seed)
            self.assertEqual(len(solver.calls[0][0]), 8)
            self.assertIsNone(r.map_from_lidar())
            r.relocalize('retry')
            for _ in range(2):
                r.observe(np.eye(4), np.ones((4,3)))
                self.finish(r)
            self.assertIsNone(solver.calls[1][1])
        finally:
            r.close()

    def test_unlocated_global_search_every_fifteen_observations(self):
        solver=Solver();solver.result=None;r=Registration(solver,{})
        try:
            for i in range(16):r.observe(np.eye(4),np.ones((4,3)));self.finish(r)
            self.assertEqual(len(solver.calls),2)
            self.assertTrue(all(c[1] is None and c[2]['dense'] for c in solver.calls))
        finally:r.close()
    def test_tilt_and_explicit_lio_origin_height(self):
        a=.3;raw=planar(1,2,.4);pitch=np.eye(4);pitch[:3,:3]=[[np.cos(a),0,np.sin(a)],[0,1,0],[-np.sin(a),0,np.cos(a)]]
        raw=raw@pitch;raw[2,3]=.7
        solver=Solver();r=Registration(solver,{'heightFrame':'lio_origin'})
        try:
            cloud=np.array([[1.,2.,3.],[2.,1.,4.]])
            r.observe(raw,cloud);self.finish(r)
            expected=cloud@pitch[:3,:3].T;expected[:,2]+=.7
            np.testing.assert_allclose(solver.calls[0][0],expected)
        finally:r.close()
    def test_map_odom_uses_measured_static_reference(self):
        correction=planar(2,3,.4);reference=planar(-1,2,.2)
        map_odom=correction@np.linalg.inv(reference)
        np.testing.assert_allclose(map_odom@reference,correction)

    def test_measured_ninety_degree_gravity_and_ground_datum(self):
        # The actual sensor up axis is Y. Only the measured gravity frame
        # changes axes; the stored map metadata supplies the ground offset.
        level=np.eye(4);level[:3,:3]=[[1,0,0],[0,0,-1],[0,1,0]]
        raw=planar(.2,.3,.1);raw[2,3]=.02
        camera=np.linalg.inv(level)@raw
        points=np.array([[1.,2.,3.],[2.,3.,4.]],dtype=np.float32)
        height=.3880819119512127
        stored=points.copy();stored[:,2]+=height
        normalized=matching_map(stored,{'heightFrame':'ground','lidarHeight':height})
        np.testing.assert_allclose(normalized,points,atol=1e-6)
        self.assertFalse(np.shares_memory(normalized,stored))
        solver=Solver();r=Registration(solver,{'heightFrame':'ground','lidarHeight':height})
        try:
            r.observe(level@camera,points);self.finish(r)
            expected=points.copy();expected[:,2]+=.02
            np.testing.assert_allclose(solver.calls[0][0],expected,atol=1e-6)
            target=r.map_from_lidar()
            self.assertAlmostEqual(target[2,3],height)
            reference=planar(-1,2,.2);reference[2,3]=-.4
            map_odom=target@np.linalg.inv(reference)
            np.testing.assert_allclose(map_odom@reference,target,atol=1e-8)
        finally:r.close()

    def test_ground_height_must_come_from_map_metadata(self):
        with self.assertRaisesRegex(ValueError,'recorded lidarHeight'):
            matching_map(np.zeros((3,3)),{'heightFrame':'ground'})

    def test_ground_minimum_preserves_original_height_threshold(self):
        height=.3880819119512127
        low=registration_min_z({'heightFrame':'ground','lidarHeight':height},.457)
        self.assertAlmostEqual(low+height,.457/2-.16)
        self.assertAlmostEqual(registration_min_z({},.457),-.16)


class Calibration(unittest.TestCase):
    def test_no_mount_is_invented_and_operator_value_persists(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {'AS2_HOME': tmp}, clear=True):
            self.assertEqual(calibration.load(), (None, None))
            first = [.1, -.2, .3, 0., 0., 0., 1.]
            calibration.save(first)
            self.assertEqual(calibration.load(), (first, 'operator'))
            second = [.2, -.2, .3, 0., 0., 0., 1.]
            calibration.save(second)
            saved = json.loads(calibration.filename().with_suffix('.previous.json').read_bytes())
            self.assertEqual(saved['transform'], first)
            self.assertEqual(calibration.load()[0], second)

    def test_bad_input_does_not_overwrite_valid_value(self):
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {'AS2_HOME': tmp}, clear=True):
            value = [.1, 0., .3, 0., 0., 0., 1.]
            calibration.save(value)
            raw = calibration.filename().read_bytes()
            for invalid in ([0.]*7, [0., 0., float('nan'), 0., 0., 0., 1.], [True]*7, []):
                with self.assertRaises(ValueError):
                    calibration.save(invalid)
                self.assertEqual(calibration.filename().read_bytes(), raw)

    def test_saved_operator_value_overrides_env_without_editing_env(self):
        text = '[0,0,0,0,0,0,1]'
        with TemporaryDirectory() as tmp, patch.dict('os.environ', {
                'AS2_HOME': tmp, 'AS2_NAV_BASE_FROM_BODY': text}, clear=True):
            self.assertEqual(calibration.load()[1], 'environment')
            value = [.1, .2, .3, 0., 0., 0., 1.]
            calibration.save(value)
            self.assertEqual(calibration.load(), (value, 'operator'))
            import os
            self.assertEqual(os.environ['AS2_NAV_BASE_FROM_BODY'], text)
