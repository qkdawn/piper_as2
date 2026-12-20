"""Offline geometry and timing. No DDS or hardware needed."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

import numpy as np

from onboard.perception.body.nav_self_filter import JointHistory, Model
from onboard.perception.lidar.nav_clock import SensorClock

ROOT = Path(__file__).resolve().parents[2]
URDF = ROOT/'.cache/sensors/as2_model/as2.urdf'


class JointTests(unittest.TestCase):
    def setUp(self):
        # Single articulated collision sphere. Its center moves from +Y to +Z.
        model = Model.__new__(Model)
        model.mount = np.eye(4)
        model.mount[0, 3] = .1
        model.chain = [('base_link', 'foot', np.eye(4), 0, np.array([1., 0., 0.]))]
        offset = np.eye(4)
        offset[1, 3] = .3
        model.shapes = [('foot', offset, 'sphere', .028)]
        model.limits = np.tile([-2., 2.], (12, 1))
        self.history = JointHistory(model)
        self.points = np.array([[-.1, .3, 0], [-.1, .34, 0], [-.1, .6, 0], [-.1, 0, .3]])

    def test_interpolation_adjacent_obstacle_and_shadow(self):
        h = self.history
        h.add(0, np.full(12, -np.pi/2))
        h.add(50_000_000, np.full(12, np.pi/2))
        result, status = h.filter(self.points, 25_000_000)
        self.assertEqual(status, dict(active=True, removed=1, span_ms=50.))
        np.testing.assert_array_equal(result, self.points[1:])
        np.testing.assert_array_equal(h.filter(self.points, 50_000_000)[0], self.points[:-1])

    def test_invalid_gap_rewind_and_no_extrapolation(self):
        h = self.history
        for ns, q, stamp in [(0, 0., 1), (100_000_000, 0., 50_000_000),
                             (110_000_000, 0., 111_000_000), (120_000_000, np.nan, 105_000_000),
                             (130_000_000, 3., 125_000_000), (140_000_000, 0., 135_000_000),
                             (135_000_000, 0., 136_000_000)]:
            h.add(ns, np.full(12, q))
            result, status = h.filter(self.points, stamp)
            self.assertIs(result, self.points)
            self.assertFalse(status['active'])

    def test_factory_cloud_and_joints_ignore_different_transport_delays(self):
        clock = SensorClock()
        source = 1_797_756_468_400_000_000
        local = 1_759_139_711_111_000_000
        first = clock.translate_ns(source, local)
        # A delayed cloud arrives after a newer pose. Both stay in source order.
        pose = clock.translate_ns(source + 40_000_000, local + 43_000_000)
        cloud = clock.translate_ns(source + 20_000_000, local + 71_000_000)
        self.assertEqual((cloud-first, pose-cloud), (20_000_000, 20_000_000))
        for ms, angle in [(19, -.05), (21, .05), (70, 1.), (72, 1.)]:
            self.history.add(source + ms*10**6, np.full(12, angle))
        result, status = self.history.filter(self.points, cloud - clock.offset)
        self.assertEqual(status, dict(active=True, removed=1, span_ms=2.))
        np.testing.assert_array_equal(result, self.points[1:])

    def test_release_rejects_partial_filter(self):
        deploy = runpy.run_path(str(ROOT/'script/deployment/deploy-navigation.py'))
        with self.assertRaisesRegex(ValueError, 'Incomplete dynamic'):
            deploy['check_filter']({'base_link_from_jt128.json'})

    @unittest.skipUnless(URDF.exists(), 'AS2 URDF cache required')
    def test_factory_echoes_follow_foot_without_expanding_nearby_space(self):
        model = Model(URDF, np.eye(4))
        q = np.array([.012, .852, -1.444, .01994, .70279, -1.55642,
                      .03786, .74367, -1.47758, -.07386, .90038, -1.43732])
        foot = model.poses(q)['FL_foot']
        xyz = np.array([[35, -29, 2], [39, -25, 20], [33, -40, 0],
                        [26, -28, 12], [49, -25, 20], [33, -49, 0]]) / 1000
        points = xyz @ foot[:3, :3].T + foot[:3, 3]
        np.testing.assert_allclose(model.filter(points, q), points)
        model.load_echo_geometry(ROOT/'onboard/perception/body/geometry/as2-edu/factory_echoes.json')
        np.testing.assert_allclose(model.filter(points, q), points[4:])
        q[4] += .5
        np.testing.assert_allclose(model.filter(points, q), points)

    @unittest.skipUnless(URDF.exists(), 'AS2 URDF cache required')
    def test_packaged_model_and_replay(self):
        deploy = runpy.run_path(str(ROOT/'script/deployment/deploy-navigation.py'))
        replay = runpy.run_path(str(ROOT/'script/verification/replay-self-filter.py'))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            mount = folder/'mount.json'
            mount.write_text('[0,0,0,0,0,0,1]')
            inputs = folder/'inputs.json'
            inputs.write_text(json.dumps({'cmu_live':str(mount), 'navigation_frontend.sh':str(mount)}))
            release = deploy['prepare'](folder, inputs, (mount, URDF))
            self.assertIn('joints', (release/'navigation_frontend.sh').read_text(encoding='utf8'))
            model = Model(release/'as2.urdf', np.eye(4))
            q = model.limits.mean(axis=1)
            poses = model.poses(q)
            centers = [(poses[n]@o)[:3, 3] for n, o, _, _ in model.shapes]
            data = dict(b10=np.array(centers+[[2.,0.,.2]]), t10=[0,0,0,0,0,0,1],
                        joint_ns=[0,20], joint_q=[q,q])
            h = JointHistory(model)
            stats = replay['compare'](replay['archived_frames'](data, h, None), h, None, None)
            self.assertEqual((stats['active'], stats['removed']), (1, 31))
            self.assertGreater(stats['changed_bins'], 0)
