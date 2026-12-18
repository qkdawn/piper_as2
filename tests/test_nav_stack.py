"""Stack lifecycle contract with mocked subprocesses. Never starts ROS or motors."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).parents[1]/'onboard'))
import nav_stack as m


class StackTests(unittest.TestCase):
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
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(m,'RELEASE',release),patch.object(m.subprocess,'Popen',popen),patch.object(m.os,'killpg',create=True) as kill:
                stack=m.Stack(nav,maps,'map-a')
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
    def test_child_exit_is_error_and_native_creation_failure_reaps(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);(root/'lib').mkdir();(root/'lib/libgomp.so.1').touch()
            children=[]
            def popen(*args,**kwargs):
                child=Mock(pid=1234+len(children));child.poll.return_value=None;children.append(child);return child
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(m,'RELEASE',root),patch.object(m.subprocess,'Popen',popen),patch.object(m.os,'killpg',create=True) as kill:
                nav=Mock(side_effect=RuntimeError('native deps absent'))
                stack=m.Stack(nav,root,'map-a')
                nav.assert_not_called()
                nav.localization={'mapId':'map-a','localized':True}
                with patch.object(m,'frame_available',return_value=True):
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
            with patch.dict('os.environ',{'AS2_HOME':str(root/'home'),'AS2_NAV_PREFIX':str(root)},clear=True),patch.object(m,'RELEASE',root),patch.object(m.subprocess,'Popen',return_value=child),patch.object(m.os,'killpg',create=True),patch.object(m,'requirements',return_value=[]),patch.object(m,'frame_available',return_value=False) as frame:
                stack=m.Stack(nav,root,'map-a')
                filters=[c for c in m.subprocess.Popen.call_args_list
                         if str(c.args[0][0]).endswith('ekf_node')]
                self.assertEqual(len(filters),1)
                self.assertIn('odometry/filtered:=/odom',filters[0].args[0])
                self.assertIn(str(root/'ekf.yaml'),filters[0].args[0])
                self.assertIn('nav-ekf-',filters[0].kwargs['env']['LD_LIBRARY_PATH'])
                for call in m.subprocess.Popen.call_args_list:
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
                stack.snapshot();nav.assert_called_once_with(root,'map-a')
                stack.close();native.close.assert_called_once()


if __name__=='__main__':unittest.main()
