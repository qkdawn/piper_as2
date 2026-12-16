from pathlib import Path
import sys
import unittest
from importlib.util import find_spec

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.lio_registration import Locator
from as2_localization.replay_prior import ReplayPrior


def local(points, pose):
    x, y, a = pose
    p = points.copy()
    c, s = np.cos(a), np.sin(a)
    p[:, :2] = (p[:, :2] - (x, y)) @ [[c, -s], [s, c]]
    return p


class Registration(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(51)
        self.points = self.rng.uniform([10, -9, -.12], [17, -4, .8], size=(300, 3))
        self.pose = (12.4, -5.2, 1.37)
        self.scan = local(self.points[:230], self.pose) + self.rng.normal(0, .01, (230, 3))

    def test_blind_and_prior(self):
        floor = self.rng.uniform([-5, -5, -.23], [5, 5, -.22], size=(1500, 3))
        loc = Locator(self.points)
        for prior in (None, (12.5, -5.25, 1.4)):
            pose = loc.locate(np.vstack([self.scan, floor]), prior)
            self.assertIsNotNone(pose)
            np.testing.assert_allclose(pose, self.pose, atol=.015)
        self.assertIsNone(loc.locate(self.scan, (0., 0., 0.)))
        self.assertIsNone(loc.locate(floor))

    def test_same_projection_different_heights(self):
        loc = Locator(np.vstack([self.points, self.points + [12., 0., .65]]))
        np.testing.assert_allclose(loc.locate(self.rng.permutation(self.scan)), self.pose, atol=.015)

    def test_alias_and_low_overlap(self):
        loc = Locator(np.vstack([self.points, self.points + [12, 0, 0]]))
        self.assertIsNone(loc.locate(self.scan))
        self.assertIsNone(loc.locate(self.scan, dense=True))
        self.assertIsNotNone(loc.locate(self.scan, self.pose))
        self.assertIsNone(Locator(self.points).locate(np.vstack([
            self.scan[:40], self.rng.uniform(-9, 9, (300, 3))])))

    @unittest.skipUnless(find_spec("cv2"), "dense MuJoCo fixture requires the Lyrical FLANN backend")
    def test_independent_ray_returns(self):
        from as2_localization.arena import Arena, ranges
        arena = Arena()
        az, el = np.meshgrid(np.arange(360)*np.pi/180, np.linspace(-.09, .24, 10))
        az, el = az.ravel(), el.ravel()

        def rays(angle):
            return np.column_stack([np.cos(angle)*np.cos(el), np.sin(angle)*np.cos(el), np.sin(el)])

        def capture(x, y, a):
            origin = np.array([x, y, .2285])
            d = ranges(arena.model, arena.d, origin, rays(az+a), arena.base)
            valid = (d > .08) & (d < 15.)
            return rays(az)[valid] * d[valid, None]

        loc = Locator(capture(0., 0., 0.))
        for pose in ((.38, .16, 1.28), (-.4, -.15, -2.73), (.3, -.3, .38)):
            scan = capture(*pose)
            guess = loc.locate(scan)
            self.assertIsNotNone(guess)
            np.testing.assert_allclose(guess, pose, atol=.05)

    def test_index_order_and_distances(self):
        # A repeated map must yield the same nearest-neighbour scores even
        # when other maps have been indexed in the meantime.
        query = np.ascontiguousarray(self.points[::3] + .06, dtype=np.float32)
        reference = Locator(self.points)
        _, d = reference._nearest(query)
        exact = np.square(query[:, None] - reference.points).sum(axis=2).min(axis=1)
        np.testing.assert_allclose(d, exact, atol=1e-7)
        Locator(self.points[::-1]*2)
        np.testing.assert_array_equal(d, Locator(self.points)._nearest(query)[1])

    def test_surface_evidence_must_be_distributed(self):
        # A competing copy is displaced in height by less than the inlier
        # radius. Only distributed evidence can disambiguate the copies.
        held = np.array([[x, y, z] for x in range(5) for y in range(5)
                         for z in (0., .4, .8)], dtype=np.float32)
        loc = Locator(np.vstack([held, held + [12., 0., .1]]))
        self.assertTrue(loc._confirm(held, (0., 0., 0.), (12., 0., 0.)))
        self.assertFalse(loc._confirm(held, (12., 0., 0.), (0., 0., 0.)))
        cluster = np.repeat(held[:3], 20, axis=0)
        self.assertFalse(loc._confirm(cluster, (0., 0., 0.), (12., 0., 0.)))

    def test_distributed_disambiguation(self):
        shared = self.rng.uniform([0, 0, 0], [6, 4, .3], size=(1500, 3))
        markers = np.array([[x, y, z] for x in (.5, 2., 4., 5.5) for y in (.3, 2., 3.7)
                            for z in np.arange(.9, 1.49, .1)])
        points = np.vstack([shared, markers])
        alias = shared + [12, 0, 0]
        pose = (2., 2., .7)
        loc = Locator(np.vstack([points, alias]))
        self.assertIsNone(loc.locate(local(shared, pose)))
        if find_spec("cv2"):
            self.assertIsNone(loc.locate(local(shared, pose), dense=True))
        np.testing.assert_allclose(loc.locate(local(points, pose)), pose, atol=.03)
        self.assertIsNone(Locator(np.vstack([points, points + [12, 0, 0]])).locate(local(points, pose)))

    def test_replay_prior(self):
        imu = np.zeros((21, 7))
        imu[:, 0] = np.arange(21)*.005
        imu[:, 4] = 1.065
        prior = ReplayPrior((1., 2., np.pi/2), 0)
        prior.advance(imu, 100000000)
        np.testing.assert_allclose(prior.xy, (1., 2.00525))
        prior.advance(imu, 300000000)
        self.assertIsNone(prior.xy)
        prior = ReplayPrior((0., 0., 0.), 0)
        for i in range(251):
            prior.advance(imu, (i+1)*100000000)
        self.assertIsNone(prior.xy)

    def test_bad_inertial_hint_cannot_override_map(self):
        loc = Locator(self.points)
        estimate = loc.locate(self.scan, self.pose)
        for offset in (.1, .8):
            hint = np.array(self.pose[:2]) + (offset, 0.)
            self.assertEqual(loc.locate(self.scan, self.pose, inertial=hint), estimate)
        alias = Locator(np.vstack([self.points, self.points + [12, 0, 0]]))
        self.assertIsNone(alias.locate(self.scan, inertial=np.array(self.pose[:2])))

    def test_corridor(self):
        points = np.array([[x, y, .2] for x in np.arange(-8, 8, .08) for y in (-1., 1.)])
        scan = local(points[100:300], (.2, .0, -.25))
        loc = Locator(points)
        self.assertIsNone(loc.locate(scan))
        self.assertIsNone(loc.locate(scan, (.2, 0., -.25)))
        self.assertIsNone(loc.locate(scan, (.2, 0., -.25), inertial=np.array([.23, 0.])))


if __name__ == "__main__":
    unittest.main()
