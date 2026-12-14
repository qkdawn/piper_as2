import math
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.bag_quality import Timeline, IMU_TOPIC, CLOUD_TOPIC


def msg(ms, *points):
    sec, ns = divmod(ms*10**6, 10**9)
    return NS(header=NS(stamp=NS(sec=sec, nanosec=ns)),
              fields=[NS(name="timestamp", offset=1, datatype=8, count=1)],
              point_step=9, width=1, height=len(points), row_step=12, is_bigendian=True,
              data=b''.join(struct.pack(">xd3x", t / 1000) for t in points))


class RecordingTests(unittest.TestCase):
    def test_replay_order_is_distinct_from_capture_order(self):
        import sqlite3
        from tempfile import TemporaryDirectory
        from sensors.bags import open_recording, messages

        with TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.db3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE topics(id, name, type, serialization_format);
                CREATE TABLE messages(id, topic_id, timestamp, data);
                INSERT INTO topics VALUES (1, '/a', 'sample', 'cdr'), (2, '/b', 'other', 'cdr');
                INSERT INTO messages VALUES (1,1,3,'a'), (2,1,2,'b'), (3,1,2,'c'), (4,2,1,'d');
            """)
            db.close()
            with open_recording(path) as reader:
                self.assertEqual([r[-1] for r in messages(reader, ['/a'])], list('bca'))
                rows = messages(reader, ['/a'], insertion_order=True)
                self.assertEqual([r[-1] for r in rows], list('abc'))
                with self.assertRaises(sqlite3.OperationalError):
                    reader.execute("DELETE FROM messages")


class TimingTests(unittest.TestCase):
    def test_two_clocks_and_coverage(self):
        t = Timeline()
        for ms in range(1000, 1081, 10):
            t.add(IMU_TOPIC, ms*10**6, msg(ms))
        t.add(CLOUD_TOPIC, 12, msg(1000, 1020, 1000))
        t.add(CLOUD_TOPIC, 11, msg(1050, 1050, 1075))
        q = t.report()
        self.assertEqual(q["cloud"]["arrival"]["backwards"], 1)
        self.assertEqual(q["cloud"]["device"]["max_gap_ms"], 50)
        self.assertEqual(q["covered"], 2)
        self.assertTrue(q["continuous"])
        self.assertEqual(q, t.report())

    def test_boundary_internal_holes_and_duplicates(self):
        t = Timeline()
        for i, ms in enumerate((1010, 1010, 1005, 1060)):
            t.add(IMU_TOPIC, 10000+i, msg(ms))
        for i, ms in enumerate((1000, 1010, 2410)):
            t.add(CLOUD_TOPIC, 10000+i, msg(ms, ms, ms+30))
        q = t.report()
        self.assertEqual(q["cloud"]["device"]["max_gap_ms"], 1400)
        self.assertEqual(q["imu"]["device"]["duplicates"], 1)
        self.assertEqual(q["imu"]["device"]["backwards"], 1)
        self.assertFalse(q["continuous"])
        self.assertIn("imu_unbracketed", q["cloud"]["frames"][0]["issues"])
        self.assertIn("imu_internal_gap", q["cloud"]["frames"][1]["issues"])
        self.assertEqual(q["covered"], 0)

    def test_missing_bad_layout_and_wrong_clock(self):
        t = Timeline()
        for i, m in enumerate([msg(1000, 1000), msg(1000, 1000), msg(1000, math.nan),
                               msg(1000, 5100, 5110), msg(1000, 1000, 1000)]):
            if i == 0:
                m.fields.clear()
            if i == 1:
                m.fields[0].offset = 2
            t.add(CLOUD_TOPIC, i, m)
        q = t.report()
        self.assertEqual(q["covered"], 0)
        self.assertFalse(q["sufficient"])
        self.assertEqual([r["issues"][0] for r in q["cloud"]["frames"]],
                         ["timestamp_missing_or_ambiguous", "timestamp_layout",
                          "timestamp_invalid_seconds", "point_clock_mismatch", "point_time_flat"])
