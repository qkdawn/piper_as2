"""Frozen-profile loading tests. No ROS nodes, sockets or subprocesses start."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

spec=importlib.util.spec_from_file_location('nav_launch',Path(__file__).parents[1]/'onboard/nav_launch.py')
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/'frozen.yaml'
        self.config={name:{'ros__parameters':dict(use_sim_time=True)} for _,name in m.NODES}
        self.config.update(global_costmap=dict(global_costmap={'ros__parameters':dict(use_sim_time=True,footprint='[[.6,.4],[-.6,.4],[-.6,-.4],[.6,-.4]]',observation_sources='scan')}),local_costmap=dict(local_costmap={'ros__parameters':dict(use_sim_time=True)}))
        self.config['controller_server']['ros__parameters']['FollowPath']=dict(plugin='nav2_mppi_controller::MPPIController',motion_model='Omni',cost_weight=3.81)
        self.config['amcl']={'ros__parameters':{'min_particles':100}}
        self.config['route_server']={'ros__parameters':{'graph_filepath':'old'}}
    def save(self):
        import yaml
        self.source.write_text(yaml.safe_dump(self.config),encoding='utf8')
        Path(str(self.source)+'.sha256').write_text(hashlib.sha256(self.source.read_bytes()).hexdigest()+'  frozen.yaml')
    def test_digest_is_mandatory_and_mismatch_rejected(self):
        self.save();self.assertEqual(m.verified_parameters(self.source),self.config)
        self.source.write_text('changed')
        with self.assertRaisesRegex(ValueError,'摘要'):m.verified_parameters(self.source)
        Path(str(self.source)+'.sha256').unlink()
        with self.assertRaises(FileNotFoundError):m.verified_parameters(self.source)
    def test_only_paths_clock_and_owned_lifecycles_change(self):
        frozen=copy.deepcopy(self.config)
        result=m.normalize(self.config,self.root,self.source,[])
        self.assertEqual(self.config,frozen)
        self.assertNotIn('amcl',result);self.assertNotIn('route_server',result)
        self.assertEqual(result['controller_server']['ros__parameters']['FollowPath'],frozen['controller_server']['ros__parameters']['FollowPath'])
        self.assertEqual(result['global_costmap']['global_costmap']['ros__parameters']['footprint'],frozen['global_costmap']['global_costmap']['ros__parameters']['footprint'])
        self.assertFalse(result['global_costmap']['global_costmap']['ros__parameters']['use_sim_time'])
        self.assertEqual(result['map_server']['ros__parameters']['yaml_filename'],str(self.root/'map.yaml'))
        self.assertEqual(result['lifecycle_manager']['ros__parameters']['node_names'],m.MANAGED)
    def test_missing_nodes_and_invalid_behavior_tree_fail_before_launch(self):
        del self.config['controller_server'];self.save()
        with self.assertRaisesRegex(ValueError,'controller_server'):m.verified_parameters(self.source)
        self.config['bt_navigator']['ros__parameters']['default_nav_to_pose_bt_xml']='/old/share/nav2_bt_navigator/behavior_trees/custom.xml'
        with self.assertRaisesRegex(ValueError,'custom.xml'):m.normalize(self.config,self.root,self.source,[])
    def test_lattice_relocation_requires_exact_recorded_source_hash(self):
        rel=Path('share/nav2_smac_planner/lattice_primitives/omni.json')
        lattice=self.root/'ros'/rel;lattice.parent.mkdir(parents=True);lattice.write_bytes(b'original primitives')
        self.config['planner_server']['ros__parameters']['lattice_filepath']='/old/.local/share/as2/ros/'+rel.as_posix()
        (self.root/'configuration.json').write_text(json.dumps(dict(lattice_sha256=hashlib.sha256(lattice.read_bytes()).hexdigest())))
        result=m.normalize(self.config,self.root,self.source,[self.root/'ros'])
        self.assertEqual(result['planner_server']['ros__parameters']['lattice_filepath'],str(lattice.resolve()))
        lattice.write_bytes(b'changed primitives')
        with self.assertRaisesRegex(ValueError,'冻结配置'):m.normalize(self.config,self.root,self.source,[self.root/'ros'])

    def test_as2_trees_have_distinct_entry_points_and_goal_policies(self):
        from xml.etree import ElementTree
        ids = {'NavigateToPoseWReplanningAndRecovery'}
        for name, planner, checker in [('navigate.xml', 'GridBased', 'goal_checker'),
                                       ('navigate-free.xml', 'FreeHeading', 'position_checker')]:
            root = ElementTree.parse(Path(m.__file__).parent/name).getroot()
            entry = root.get('main_tree_to_execute')
            self.assertTrue(entry)
            self.assertNotIn(entry, ids)
            ids.add(entry)
            self.assertEqual([bt.get('ID') for bt in root.findall('BehaviorTree')], [entry])
            self.assertEqual(root.find('.//PlannerSelector').get('default_planner'), planner)
            self.assertEqual(root.find('.//FollowPath').get('goal_checker_id'), checker)

    def test_behavior_tree_resolves_to_installed_native_prefix(self):
        rel=Path('share/nav2_bt_navigator/behavior_trees/navigate.xml')
        tree=self.root/'ros'/rel;tree.parent.mkdir(parents=True);tree.write_text('<root/>')
        self.config['bt_navigator']['ros__parameters']['default_nav_to_pose_bt_xml']='/old/.local/share/as2/ros/'+rel.as_posix()
        result=m.normalize(self.config,self.root,self.source,[self.root/'ros'])
        self.assertEqual(result['bt_navigator']['ros__parameters']['default_nav_to_pose_bt_xml'],str(tree.resolve()))


if __name__=='__main__':unittest.main()
