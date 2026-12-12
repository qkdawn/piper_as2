from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"web"))
import robot_state
from lab.control import Lab
from simulation.manager import Simulation


class RobotStateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = SimpleNamespace(lab=Lab(Path(tmp.name)/"scene.json"), simulation=Simulation())
        self.addCleanup(self.server.lab.close)
        self.addCleanup(self.server.simulation.close)

    def test_source_required_no_substitution(self):
        for query in ({}, {"source":["live"]}, {"source":["lab", "mujoco"]},
                      {"source":["snapshot"], "index":["-1"]}, {"source":["lab"], "token":["x"]}):
            self.assertEqual(robot_state.read(self.server, query, list)[0], 400)
        status, stopped = robot_state.read(self.server, {"source":["mujoco"]}, list)
        self.assertEqual(status, 200)
        self.assertFalse(stopped["valid"])
        self.assertIsNone(self.server.simulation.process)
        self.assertEqual(len(stopped["joints_rad"]), 12)
        self.assertEqual(set(stopped["joints_rad"].values()), {None})
        self.assertEqual(robot_state.read(self.server, {"source":["snapshot"]}, list)[0], 404)

    def test_partial_snapshot(self):
        sample = {"rt/lf/lowstate":{"motor_state":[{"q":0}, {"q":False}, {"q":float("nan")}],
                                    "imu_state":{"quaternion":[0,0,0,0]}},
                  "rt/lf/sportmodestate":{"imu_state":{"quaternion":[1,0,0,0]}}}
        s = robot_state.snapshot(dict(samples=sample, file="example", ended="2026-01-01"))
        self.assertTrue(s["valid"])
        self.assertEqual(s["quaternion_wxyz"], [1,0,0,0])
        self.assertEqual(s["joints_rad"]["FR_hip_joint"], 0)
        self.assertEqual(sum(x is not None for x in s["joints_rad"].values()), 1)
        self.assertIsNone(s["position_m"])
        self.assertIsNone(s["time"])
        self.assertFalse(s["synchronized"])

    def test_planar_and_episode(self):
        lab = self.server.lab
        a = robot_state.read(self.server, {"source":["lab"]}, list)[1]
        self.assertEqual(a["position_m"], [1.1, 1.3, 0.])
        self.assertEqual(a["arms"][0]["source"], "virtual_relative_target")
        lab.episodes.begin(lab)
        lab.episodes.capture(lab, "finish")
        b = robot_state.read(self.server, {"source":["episode"]}, list)[1]
        self.assertEqual(b["position_m"], a["position_m"])
        self.assertNotEqual(b["instance"], a["instance"])
        self.assertEqual(b["frame"], 0)
        self.assertEqual(b["source"], "episode")
        self.assertIsNone(lab.owner)
        lab.reset()
        self.assertNotEqual(robot_state.read(self.server, {"source":["lab"]}, list)[1]["instance"],
                            a["instance"])
