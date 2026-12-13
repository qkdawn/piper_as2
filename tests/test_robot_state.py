from pathlib import Path
import sys
from unittest.mock import patch
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"web"))
import robot_state
from lab.episodes import training_arrays
from simulation.manager import Simulation


class RobotStateTests(unittest.TestCase):
    def setUp(self):
        self.server = SimpleNamespace(simulation=Simulation())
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

    def test_export_saved_episode_without_running_a_simulator(self):
        hand = dict(xyz_m=[0,0,0], quat_xyzw=[0,0,0,1], gripper_fraction=.5)
        frame = dict(t=.1, pose_m_rad=[1.1,1.3,0.], source="quest", phase="idle",
                     velocity=None, localized=True, quest=dict(arms=[hand],body_delta=[0,0,0]))
        doc = dict(id="example",source="offline_kinematic", schema=1,physical_feedback=False,
                   scene=dict(id="room"), frames=[frame])
        with patch("robot_state.latest", return_value=doc):
            status,sample = robot_state.read(self.server, {"source":["episode"]}, list)
        self.assertEqual(status,200)
        self.assertEqual(sample["position_m"],[1.1,1.3,0.])
        self.assertEqual(sample["arms"],[hand])
        self.assertEqual(training_arrays(doc)["piper"].shape,(1,8))
        self.assertEqual(robot_state.read(self.server, {"source":["lab"]}, list)[0],400)
