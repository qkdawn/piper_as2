"""Offline gate rules. No middleware, device or live map required."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization.tunnel import Network


class TunnelTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"roads.json"
        self.path.write_text(json.dumps(dict(revision="mapA", nodes=[[0,0], [2,0], [0,2], [2,2]],
            edges=[[0,1,"candidate"], [0,2,"open"], [2,3,"open"], [1,3,"closed"]])))
        self.net = Network(self.path, "mapA")
        self.addCleanup(self.net.close)

    def scan(self, r, frames):
        rays = [math.inf]*180
        rays[88:93] = [r]*5
        for _ in range(frames):
            self.net.observe((0,0,0), rays)
        return self.net.edges[0][2]

    def test_graph(self):
        graph, opened, closed = self.net.graph()
        self.assertEqual(len(graph["features"]), 12)
        self.assertEqual(opened, [65533,65532,65531,65530])
        self.assertEqual(closed, [65535,65534,65529,65528])
        with self.assertRaises(ValueError):
            self.net.check([[0,0],[2,0]])
        with self.assertRaises(ValueError):
            self.net.nearest([.6,0])
        with self.assertRaises(ValueError):
            Network(self.path, "mapB")

    def test_confirm_and_restore(self):
        self.assertEqual(self.scan(math.inf, 15), "candidate")
        self.assertEqual(self.scan(3., 11), "candidate")
        self.assertEqual(self.scan(3., 1), "open")
        self.assertEqual(self.scan(1., 3), "open")
        self.assertEqual(self.scan(.25, 1), "open")
        self.assertEqual(self.scan(1., 4), "blocked")
        self.assertEqual(self.scan(math.nan, 18), "blocked")
        self.assertEqual(self.scan(3., 12), "reopened")
        self.net.check([[0,0],[2,0]])
        self.net.close()
        restored = Network(self.path, "mapA")
        self.addCleanup(restored.close)
        self.assertEqual(restored.edges[0][2], "reopened")
        self.assertEqual(restored.edges[-1][2], "closed")

    def test_retirement(self):
        self.net.change(0, "retired")
        self.assertEqual(self.scan(3., 20), "retired")
        with self.assertRaises(ValueError):
            self.net.change(0, "open")
        self.net.change(0, "candidate")
        self.assertEqual(self.scan(3., 12), "open")

    def test_extension(self):
        original = self.net.graph()[1:]
        self.net.discover(1, [4.,0.])
        self.assertEqual(self.net.edges[-1], [1,4,"candidate"])
        self.assertEqual(original[0], self.net.graph()[1])
        self.assertEqual(original[1], self.net.graph()[2][:-2])
        with self.assertRaises(ValueError):
            self.net.discover(1, [4.,0.])
