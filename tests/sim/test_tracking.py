"""Exercise the generated Lyrical launch parameters without starting DDS."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"ros2_ws/src/as2_localization"))
from as2_localization import tracking
from as2_localization.as2 import RADIUS, STOP_RADIUS


class Tracking(unittest.TestCase):
    def test_controller_smoother_and_safety_chain(self):
        with tempfile.TemporaryDirectory() as prefix, patch.dict("os.environ", CONDA_PREFIX=prefix):
            lattice = Path(prefix)/"share/nav2_smac_planner/sample_primitives/5cm_resolution/0.5m_turning_radius/omni"
            lattice.mkdir(parents=True)
            (lattice/"output.json").write_text(json.dumps(dict(lattice_metadata=dict(
                motion_model="omni", grid_resolution=.05))))
            from as2_localization.runtime import settings
            work = Path(prefix)
            self.assertEqual(settings("mapping", work), ([], {}))
            (work/"room.yaml").write_text("image: room.pgm")
            with self.assertRaises(ValueError):
                settings("localization", work)
            with patch("as2_localization.runtime.map_server_yaml", return_value=work/"room.yaml"):
                programs, params = settings("localization", work)
            summary = {}
            tracking.configure(programs, params, diagnostics=summary)
            navigator = params["bt_navigator"]["ros__parameters"]
            from as2_localization.runtime import configure_navigation, free_heading_tree
            share = work/"share/nav2_bt_navigator/behavior_trees"
            share.mkdir(parents=True)
            for network in (None, work/"network.geojson"):
                name = ("navigate_w_routing_global_planning_and_control_w_recovery.xml" if network
                        else "navigate_to_pose_w_replanning_and_recovery.xml")
                source = share/name
                data = ('<root><PlannerSelector default_planner="GridBased"/>'
                        + ('<RemovePassedGoals radius="3.0"/>' if network else '') + '</root>')
                source.write_text(data)
                configure_navigation(params, work, network)
                self.assertEqual(source.read_text(), data)
                for xml, planner_id in [(navigator["default_nav_to_pose_bt_xml"], "GridBased"),
                                        (free_heading_tree(work, network), "FreeHeading")]:
                    tree = ET.parse(xml)
                    self.assertEqual(tree.find(".//PlannerSelector").get("default_planner"), planner_id)
                    if network:
                        self.assertNotIn("radius", tree.find(".//RemovePassedGoals").attrib)
                        self.assertEqual(params["route_server"]["ros__parameters"]["graph_filepath"], str(network))
            planner = params["planner_server"]["ros__parameters"]
            self.assertEqual(planner["FreeHeading"]["goal_heading_mode"], "ALL_DIRECTION")
            self.assertNotIn("goal_heading_mode", planner["GridBased"])
            ctrl = params["controller_server"]["ros__parameters"]["FollowPath"]
            smooth = params["velocity_smoother"]["ros__parameters"]
            self.assertEqual(ctrl["omni"]["plugin"], "mppi::OmniMotionModel")
            self.assertGreater(ctrl["vy_max"], 0)
            self.assertLess(ctrl["vx_min"], 0)
            self.assertEqual(smooth["max_velocity"], [ctrl["vx_max"], ctrl["vy_max"], ctrl["wz_max"]])
            self.assertEqual(smooth["min_velocity"], [ctrl["vx_min"], -ctrl["vy_max"], -ctrl["wz_max"]])
            self.assertEqual(smooth["max_accel"], [ctrl["ax_max"], ctrl["ay_max"], ctrl["az_max"]])
            self.assertEqual(smooth["max_decel"], [ctrl["ax_min"], ctrl["ay_min"], -ctrl["az_max"]])
            for key in ("PathAngleCritic", "PreferForwardCritic", "GoalAngleCritic"):
                self.assertIn(key, ctrl["critics"])
                self.assertNotIn(key, ctrl)
            self.assertEqual(summary["ay_min"]["value"], ctrl["ay_min"])
            for key in ("global_costmap", "local_costmap"):
                self.assertEqual(params[key][key]["ros__parameters"]["robot_radius"], RADIUS)
            from copy import deepcopy
            from as2_localization import unitree_geometry
            pilot = deepcopy(params)
            unitree_geometry.configure(pilot)
            for key in ("global_costmap", "local_costmap"):
                layer = pilot[key][key]["ros__parameters"]
                self.assertNotIn("robot_radius", layer)
                np.testing.assert_allclose(json.loads(layer["footprint"]),
                                           [[.549,.386],[-.556,.386],[-.556,-.386],[.549,-.386]])
            mppi = pilot["controller_server"]["ros__parameters"]["FollowPath"]
            for name in ("CostCritic", "TrajectoryValidator"):
                self.assertTrue(mppi[name]["consider_footprint"])
            stop = pilot["collision_monitor"]["ros__parameters"]["CheckBase"]
            self.assertNotIn("radius", stop)
            self.assertEqual(stop["action_type"], "stop")
            np.testing.assert_allclose(json.loads(stop["points"])[0], [.619,.456])
            monitor = params["collision_monitor"]["ros__parameters"]
            self.assertEqual(monitor["CheckBase"]["radius"], STOP_RADIUS)
            self.assertEqual(monitor["cmd_vel_in_topic"], "cmd_vel_smoothed")
            self.assertEqual(monitor["cmd_vel_out_topic"], "cmd_vel")
            self.assertEqual(summary["resolution"]["value"], .02)
            self.assertEqual(params["local_costmap"]["local_costmap"]["ros__parameters"]["resolution"], .02)
            self.assertIsNone(tree.find(".//SmoothPath"))
            self.assertEqual(ctrl["batch_size"], 2000)
            self.assertEqual(summary["xy_goal_tolerance"]["value"], .032)
            self.assertFalse(params["controller_server"]["ros__parameters"]["goal_checker"]["stateful"])
            self.assertEqual(monitor["CheckBase"]["radius"], STOP_RADIUS)
            self.assertEqual(summary["controller_frequency"]["value"], 10.)
            params["global_costmap"]["global_costmap"]["ros__parameters"]["resolution"] = .1
            with self.assertRaises(ValueError):
                tracking.configure_lyrical(programs, params)
