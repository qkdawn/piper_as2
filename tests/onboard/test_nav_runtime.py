"""Map transfer tests run without ROS, sockets, SDK or a simulator."""
import sys
from unittest.mock import Mock, patch
import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

board = Path(__file__).resolve().parents[2] / 'onboard'
sys.path.extend([str(board / 'navigation/stack'), str(board / 'mapping/localization'), str(board / 'perception/lidar')])
import nav_stack as stack_module

import nav_launch
import nav_runtime as m


class Runtime:
    def __init__(self): self.phase, self.closed = 'localizing', False
    def snapshot(self): return dict(phase=self.phase, error='')
    def close(self): self.closed = True


class MapRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.launched = []
        def launch(folder, map_id):
            runtime = Runtime()
            self.launched.append((folder,map_id,runtime))
            return runtime
        self.manager = m.MapRuntime(self.folder.name, launch)
        self.addCleanup(self.manager.close)
        self.map = 'a'*32
    def bundle(self, map_id=None, **update):
        key = map_id or self.map
        grid = dict(width=2,height=2,resolution=.05,origin=[-1,2,.1],
                    pixels=base64.b64encode(bytes([0,254,205,100])).decode())
        grid.update(update)
        return json.dumps(dict(mapId=key,grid=grid)).encode()
    def begin(self, payload=None, key=None):
        key = key or self.map
        payload = payload or self.bundle(key)
        begin=dict(op='map_begin',mapId=key,size=len(payload),sha=hashlib.sha256(payload).hexdigest())
        self.manager.command(begin)
        return payload,begin
    def chunk(self, raw, offset=0, key=None):
        return self.manager.command(dict(op='map_chunk',mapId=key or self.map,offset=offset,
                     data=base64.b64encode(raw).decode()))
    def commit(self, key=None):
        return self.manager.command(dict(op='map_commit',mapId=key or self.map))
    def loaded(self):
        payload,_=self.begin()
        self.chunk(payload)
        self.commit()
        self.launched[-1][2].phase='ready'
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
    def test_flip_dimensions_origin_and_only_ready_marks_active(self):
        raw,_ = self.begin()
        self.chunk(raw)
        s = self.commit()
        self.assertIsNone(s['mapId'])
        self.assertEqual(s['phase'],'localizing')
        folder = self.launched[0][0]
        self.assertEqual((folder/'map.pgm').read_bytes(),b'P5\n2 2\n255\n'+bytes([205,100,0,254]))
        cfg=json.loads((folder/'map.yaml').read_text())
        self.assertEqual(cfg['origin'],[-1,2,.1])
        self.assertEqual(cfg['resolution'],.05)
        self.assertGreater(205/255, cfg['free_thresh'])
        self.launched[0][2].phase='ready'
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
        self.commit()
        self.assertEqual(len(self.launched),1)
    def test_begin_chunk_retries_and_order(self):
        raw,begin=self.begin()
        self.chunk(raw[:11])
        self.manager.command(begin)
        self.chunk(raw[:11])
        self.assertEqual(self.manager.snapshot()['upload']['nextOffset'],11)
        for data,offset in [(b'bad',0),(raw[15:],15)]:
            with self.assertRaises(ValueError):self.chunk(data,offset)
        with self.assertRaises(ValueError):self.commit()
        self.chunk(raw[11:],11)
        self.commit()
        self.assertEqual(len(self.launched),1)
    def test_failed_transfer_keeps_previous_map_and_runtime(self):
        self.loaded()
        previous=self.launched[0][2]
        other='b'*32
        raw,_=self.begin(key=other)
        self.chunk(b'x'*len(raw),key=other)
        with self.assertRaisesRegex(ValueError,'摘要'):self.commit(other)
        self.assertFalse(previous.closed)
        self.assertEqual(self.manager.snapshot()['mapId'],self.map)
        self.assertTrue((Path(self.folder.name)/self.map/'map.pgm').exists())
    def test_switch_and_reload_stop_previous_before_launch(self):
        self.loaded()
        other = 'b'*32
        raw, _ = self.begin(key=other)
        with self.assertRaises(ValueError):
            self.manager.reload()
        self.chunk(raw, key=other)
        launch = self.manager.launcher

        def replace(folder, map_id):
            self.assertTrue(self.launched[-1][2].closed)
            self.assertIsNone(self.manager.active_map_id)
            self.assertEqual(folder, Path(self.folder.name)/other)
            return launch(folder, map_id)

        self.manager.launcher = replace
        self.assertEqual(self.commit(other)['phase'], 'localizing')
        self.assertIsNone(self.manager.active_map_id)
        self.launched[-1][2].phase = 'ready'
        self.assertEqual(self.manager.snapshot()['mapId'], other)
        self.manager.reload()
        self.assertIsNone(self.manager.active_map_id)
        self.assertEqual([key for _, key, _ in self.launched], [self.map, other, other])

    def test_failed_launch_drops_stale_readiness_and_reload_uses_last_launch(self):
        self.loaded()
        other = 'b'*32
        raw, _ = self.begin(key=other)
        self.chunk(raw, key=other)
        with patch.object(self.manager, 'launcher', side_effect=OSError('missing')):
            with self.assertRaisesRegex(ValueError, 'missing'):
                self.commit(other)
            state = self.manager.snapshot()
            self.assertEqual(state['candidateMapId'], other)
            self.assertIsNone(state['mapId'])
            self.assertEqual(state['runtime']['phase'], 'error')
            with self.assertRaisesRegex(ValueError, 'missing'):
                self.manager.reload()
        self.manager.reload()
        self.assertEqual(self.manager.snapshot()['candidateMapId'], self.map)
        self.assertEqual(self.launched[-1][1], self.map)

    def test_invalid_grid_never_launches_or_replaces(self):
        for changes in [dict(width=-1),dict(height=True),dict(resolution=0),dict(origin=[0,0,float('nan')]),dict(pixels='AA==')]:
            raw,_=self.begin(self.bundle(**changes))
            self.chunk(raw)
            with self.assertRaises(ValueError):self.commit()
        self.assertEqual(self.launched,[])
    def test_same_identity_cannot_replace_different_map(self):
        self.loaded()
        raw,_=self.begin(self.bundle(origin=[9,9,0]))
        self.chunk(raw)
        with self.assertRaisesRegex(ValueError,'不同内容'):self.commit()
        self.assertFalse(self.launched[0][2].closed)
    def test_path_escape_and_launch_failure_are_explicit(self):
        with self.assertRaises(ValueError): self.begin(key='../map')
        for key in ['a'*32,'b'*64,'pcd-'+'c'*64]:self.assertEqual(m.identity(key),key)
        raw,_=self.begin()
        self.chunk(raw)
        def fail(*args):raise OSError('Nav2 missing')
        self.manager.launcher=fail
        with self.assertRaisesRegex(ValueError,'Nav2 missing'):self.commit()
        self.assertEqual(self.manager.snapshot()['phase'],'error')
        self.assertIsNone(self.manager.snapshot()['mapId'])
        self.assertTrue((Path(self.folder.name)/self.map/'map.pgm').exists())
    def test_failed_localization_invalidates_active_identity(self):
        self.loaded()
        self.launched[0][2].phase='localizing'
        self.assertIsNone(self.manager.snapshot()['mapId'])


class StackTests(unittest.TestCase):
    def test_smoother_is_the_final_velocity_publisher(self):
        for name in ('controller_server', 'behavior_server'):
            self.assertEqual(stack_module.REMAPS[name], [('cmd_vel', 'cmd_vel_nav')])
        self.assertEqual(stack_module.REMAPS['velocity_smoother'],
                         [('cmd_vel', 'cmd_vel_nav'), ('cmd_vel_smoothed', 'cmd_vel')])

    def test_native_requires_active_lifecycles_and_action_server(self):
        launcher = Mock(remappings={})
        client = launcher.node.create_client.return_value
        client.service_is_ready.return_value = True
        state = client.call_async.return_value.result.return_value.current_state
        state.id = 2
        with TemporaryDirectory() as folder, patch.dict(sys.modules, {'lifecycle_msgs.srv': Mock()}):
            runtime = nav_launch.NativeRuntime(launcher, folder, {}, [])
            self.addCleanup(runtime.close)
            self.assertEqual(runtime.snapshot()['phase'], 'localizing')
            self.assertEqual(runtime.snapshot()['phase'], 'localizing')
            state.id = 3
            launcher.client.server_is_ready.return_value = False
            self.assertEqual(runtime.snapshot()['phase'], 'localizing')
            launcher.client.server_is_ready.return_value = True
            self.assertEqual(runtime.snapshot()['phase'], 'ready')
            client.service_is_ready.return_value = False
            self.assertEqual(runtime.snapshot()['phase'], 'localizing')
            runtime.close()
            self.assertEqual(launcher.node.destroy_client.call_count, len(nav_launch.MANAGED))

    def test_native_shutdown_signals_only_direct_children_and_reaps_timeout(self):
        with TemporaryDirectory() as folder, patch.object(stack_module.subprocess, 'Popen') as spawn:
            processes = stack_module.Processes(folder)
            processes.start('map_server', ['map_server'])
            child = spawn.return_value
            child.poll.return_value = None
            child.wait.side_effect = [stack_module.subprocess.TimeoutExpired('map_server', 5), 0]
            processes.close()
            processes.close()
            child.send_signal.assert_called_once()
            child.kill.assert_called_once()
            self.assertEqual(child.wait.call_count, 2)

    def test_missing_mount_remains_unready_and_shutdown_scopes_children(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);release=root/'release';release.mkdir();maps=root/'map';maps.mkdir()
            (root/'lib').mkdir();(root/'lib/libgomp.so.1').touch();(release/'nav_drive.py').touch()
            calls=[]
            def popen(args,**kwargs):
                child=Mock(pid=1234+len(calls));child.poll.return_value=None
                calls.append((args,kwargs,child));return child
            native=Mock();native.snapshot.return_value={'phase':'ready','error':''}
            nav=Mock(return_value=native)
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(stack_module,'RELEASE',release),patch.object(stack_module.subprocess,'Popen',popen),patch.object(stack_module.os,'killpg',create=True) as kill:
                stack=stack_module.Stack(nav,maps,'map-a')
                self.assertNotIn('odometryFilter',stack.snapshot())
                commands=[r[0] for r in calls]
                self.assertEqual([c[-1] for c in commands[:2]],['clock','lio'])
                self.assertFalse(any(str(release/'nav_sensors.py') in c for c in commands))
                self.assertFalse(any('as2_ekf' in str(c) for c in commands))
                self.assertEqual(commands[-1][-1],'drive')
                localized=next(row for row in calls if str(release/'nav_localization.py') in row[0])
                self.assertEqual(localized[1]['env']['LD_PRELOAD'],str(root/'lib/libgomp.so.1'))
                for row in calls:
                    if row is not localized:self.assertNotIn('LD_PRELOAD',row[1]['env'])
                    self.assertTrue(row[1]['start_new_session'])
                state=stack.snapshot();self.assertEqual(state['phase'],'localizing')
                self.assertTrue(any('BASE_FROM_BODY' in r for r in state['requirements']))
                calls[0][2].poll.return_value=7
                self.assertEqual(stack.snapshot()['phase'],'error')
                self.assertIn('sensor_clock',stack.snapshot()['error'])
                stack.close();stack.close()
                self.assertEqual(kill.call_count,len(calls));native.close.assert_not_called()
                nav.assert_not_called()
    def test_factory_pose_is_the_only_ekf_input(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'lib').mkdir()
            (root/'lib/libgomp.so.1').touch()
            env = dict(AS2_HOME=folder, AS2_NAV_PREFIX=folder, AS2_NAV_ODOMETRY='robot_pose',
                       AS2_NAV_BASE_FROM_BODY='[0.3,0,0.4,0,0,0,1]')
            with (patch.dict('os.environ', env, clear=True), patch.object(stack_module, 'RELEASE', root),
                  patch.object(stack_module.Processes, 'start') as start):
                stack = stack_module.Stack(Mock(), root, 'map-a')
                commands = {call.args[0]: call.args[1] for call in start.call_args_list}
                self.assertEqual(set(commands), {'as2_ekf', 'nav_factory', 'nav_localization', 'nav_perception'})
                self.assertEqual(stack.snapshot()['odometryFilter'], 'EKF')
                self.assertIn('/as2_nav/lio_odom:=/as2_nav/factory_odom', commands['as2_ekf'])
                self.assertIn('frequency:=50.0', commands['as2_ekf'])
                stack.close()

    def test_child_exit_is_error_and_native_creation_failure_reaps(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);(root/'lib').mkdir();(root/'lib/libgomp.so.1').touch()
            children=[]
            def popen(*args,**kwargs):
                child=Mock(pid=1234+len(children));child.poll.return_value=None;children.append(child);return child
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(stack_module,'RELEASE',root),patch.object(stack_module.subprocess,'Popen',popen),patch.object(stack_module.os,'killpg',create=True) as kill:
                nav=Mock(side_effect=RuntimeError('native deps absent'))
                stack=stack_module.Stack(nav,root,'map-a')
                nav.assert_not_called()
                nav.localization={'mapId':'map-a','localized':True}
                with patch.object(stack_module,'frame_available',return_value=True):
                    result=stack.snapshot()
                    self.assertEqual(result['phase'],'error')
                    self.assertIn('native deps',result['error'])
                    self.assertEqual(stack.snapshot()['phase'],'error')
                nav.assert_called_once()
                self.assertEqual(kill.call_count,len(children))
                for child in children:child.wait.assert_called_once()

    def test_native_starts_once_after_matching_localization_and_real_frame(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);(root/'lib').mkdir();(root/'lib/libgomp.so.1').touch();(root/'nav_drive.py').touch()
            child=Mock(pid=1234);child.poll.return_value=None
            native=Mock();native.snapshot.return_value={'phase':'ready','error':'','lifecycles':{'map_server':3}}
            nav=Mock(return_value=native)
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(stack_module,'RELEASE',root),patch.object(stack_module.subprocess,'Popen',return_value=child),patch.object(stack_module.os,'killpg',create=True),patch.object(stack_module,'frame_available',return_value=False) as frame:
                stack_module.os.environ['AS2_NAV_BASE_FROM_BODY']='[0,0,0,0,0,0,1]'
                stack=stack_module.Stack(nav,root,'map-a')
                filters=[c for c in stack_module.subprocess.Popen.call_args_list
                         if str(c.args[0][0]).endswith('ekf_node')]
                self.assertEqual(len(filters),1)
                self.assertIn('odometry/filtered:=/odom',filters[0].args[0])
                self.assertIn(str(root/'ekf.yaml'),filters[0].args[0])
                self.assertNotIn('frequency:=50.0',filters[0].args[0])
                self.assertIn('nav-ekf-',filters[0].kwargs['env']['LD_LIBRARY_PATH'])
                for call in stack_module.subprocess.Popen.call_args_list:
                    if call is not filters[0]:
                        self.assertNotIn('LD_LIBRARY_PATH',call.kwargs['env'])
                self.assertEqual(stack.snapshot()['phase'],'localizing')
                nav.assert_not_called();frame.assert_not_called()
                nav.localization={'mapId':'wrong','localized':True,'sensorPose':[1,2,3]}
                self.assertEqual(stack.snapshot()['phase'],'localizing')
                frame.assert_not_called()
                nav.localization={'mapId':'map-a','localized':False,'error':'ambiguous candidates'}
                self.assertEqual(stack.snapshot()['localization']['error'],'ambiguous candidates')
                nav.assert_not_called()
                nav.localization={'mapId':'map-a','localized':True,'sensorPose':[1,2,3],'score':.8}
                self.assertEqual(stack.snapshot()['phase'],'localizing')
                nav.assert_not_called()
                frame.return_value=True
                result=stack.snapshot()
                self.assertEqual(result['phase'],'ready')
                self.assertEqual(result['localization']['score'],.8)
                self.assertEqual(result['localization']['sensorPose'],[1,2,3])
                frame.return_value=False
                self.assertEqual(stack.snapshot()['phase'],'localizing')
                frame.return_value=True
                self.assertEqual(stack.snapshot()['phase'],'ready')
                nav.assert_called_once_with(root)
                stack.close();native.close.assert_called_once()


if __name__=='__main__':unittest.main()
