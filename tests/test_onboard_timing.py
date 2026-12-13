import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path

from script.onboard_timing import analyze, STREAMS, summarize


class TimingTests(unittest.TestCase):
    def test_independent_epochs_and_gap_boundary(self):
        rows = [(10, 9000000000), (20000010, 9020000000), (1050000010, 9050000000)]
        report = summarize(rows, 20000000)
        self.assertEqual(report["device_gaps"], 1)
        self.assertEqual(report["first_plus_one_s_at_bag_s"], 1.05)
        self.assertEqual(report["largest_step_excess_ms"], 1000)
        self.assertEqual(report["elapsed_difference_s"], 1)

    def test_invalid_timeline(self):
        for rows in [[(1, 2), (2, 2)], [(2, 1), (1, 2)], [(1, 2), (3, 1)]]:
            self.assertIsNone(summarize(rows, 10)["elapsed_difference_s"])
        with self.assertRaises(ValueError):
            summarize([], 10)

    def test_sqlite_headers_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db3"
            with self.assertRaises(sqlite3.OperationalError):
                analyze(path)
            self.assertFalse(path.exists())
            db = sqlite3.connect(path)
            try:
                db.executescript("""CREATE TABLE topics(id,name,type,serialization_format);
                    CREATE TABLE messages(id INTEGER PRIMARY KEY,topic_id,timestamp,data);""")
                for i, (name, (kind, _)) in enumerate(STREAMS.items()):
                    db.execute("INSERT INTO topics VALUES(?,?,?,'cdr')", (i, name, 'sensor_msgs/msg/'+kind))
                    for ns in (1, 100):
                        header = struct.pack("<4siI", b"\x00\x01", 10, ns)
                        db.execute("INSERT INTO messages VALUES(NULL,?,?,?)", (i, ns, header))
                db.commit()
                before = path.read_bytes()
                self.assertEqual(analyze(path)[name]["elapsed_difference_s"], 0)
                self.assertEqual(before, path.read_bytes())
                db.execute("UPDATE messages SET data=x'00'")
                db.commit()
                with self.assertRaises(ValueError):
                    analyze(path)
            finally:
                db.close()
