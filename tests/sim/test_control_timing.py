"""Offline timing ingestion, including partial writes and consecutive goals."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.evaluation import Evaluation


class Timing(unittest.TestCase):
    def test_report_only_new_complete_records(self):
        with TemporaryDirectory() as folder:
            log = Path(folder)/"controller_server.log"
            log.write_bytes(b"AS2_MPPI_NS 999999999\n")
            run = Evaluation(0., (0., 0., 0.))
            run.attach_timing(log, 10.)

            def read():
                return run.report((0., 0., 0.), None, 0)["evaluation"]

            self.assertIsNone(read()["controlTimeouts"])
            with log.open("ab") as stream:
                stream.write(b"unrelated\nAS2_MPPI_NS broken\nAS2_MPPI_NS 100000000\nAS2_MPPI_NS 12")
            self.assertEqual(read()["controlSamples"], 1)
            self.assertEqual(read()["controlTimeouts"], 0)
            with log.open("ab") as stream:
                stream.write(b"0000000\n")
            metrics = read()
            self.assertEqual(metrics["controlSamples"], 2)
            self.assertEqual(metrics["controlTimeouts"], 1)
            self.assertAlmostEqual(metrics["controlP50Ms"], 110.)
            self.assertAlmostEqual(metrics["controlP95Ms"], 119.)
            self.assertAlmostEqual(metrics["controlP99Ms"], 119.8)
            self.assertEqual(read(), metrics)
