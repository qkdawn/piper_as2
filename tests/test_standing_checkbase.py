"""Offline profile checks without ROS, real scans or robot access."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

import numpy as np

from onboard.nav_launch import verified_parameters
from onboard.nav_perception import filter_echoes, load_echo_mask


class StandingProfileTests(unittest.TestCase):
    def test_fixed_echo_only_and_unchanged_navigation(self):
        root = Path(__file__).resolve().parents[1]
        build = runpy.run_path(str(root / 'script/standing-checkbase.py'))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            reference = folder / 'reference.npz'
            clouds = {str(i): np.array([[.10, 0, 0], [.04 + .02*i, .06, 0],
                                        [.21, 0, 0]]) for i in range(4)}
            np.savez(reference, **clouds)
            self.assertIsNone(load_echo_mask(folder))
            build['prepare'](reference, folder, None)
            mask = load_echo_mask(folder)
            scan = np.array([[.102, 0, 0], [.04, .06, 0], [.21, 0, 0], [.10, .012, 0]])
            np.testing.assert_array_equal(filter_echoes(scan, mask), scan[1:])
            self.assertIs(filter_echoes(scan, None), scan)
            self.assertEqual(filter_echoes(scan[:0], mask).shape, (0, 3))
            original = verified_parameters(root / 'onboard/navigation.yaml')
            candidate = verified_parameters(folder / 'navigation.yaml')
            def take_points(config):
                return json.loads(config['collision_monitor']['ros__parameters']['CheckBase'].pop('points'))
            take_points(original)
            self.assertEqual(take_points(candidate), [[.34,.233],[-.405,.233],[-.405,-.226],[.34,-.226]])
            self.assertEqual(original, candidate)
            with self.assertRaises(ValueError):
                build['calibration']([clouds['0']] * 4)
