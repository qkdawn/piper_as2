"""Only temporary files. No ROS node, device, motion or live configuration."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]/'onboard'))
import nav_calibration as calibration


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
