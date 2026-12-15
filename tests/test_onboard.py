"""Offline tests. No ssh or live ROS graph."""
import importlib.util
import json
import signal
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.as2_fixture import bag_db

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location('local_test_module', ROOT/path)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, 'path', [str((ROOT / path).parent), *sys.path]):
        spec.loader.exec_module(module)
    return module


def load_slam():
    with patch.dict(sys.modules, profile_as2=load('onboard/profile_as2.py'), fcntl=Mock()):
        return load('onboard/slam.py')


class OnboardTests(unittest.TestCase):
    def test_interrupted_job_is_not_restarted(self):
        mod = load_slam()
        with TemporaryDirectory() as tmp, patch.object(mod.subprocess, 'Popen') as launch:
            root = Path(tmp)
            mod.LATEST = root / 'latest.json'
            job = 'record-123456abcdef'
            mod.save(root/'as2-job.json', dict(job=job))
            mod.Path = lambda name: root if name == 'logs' else Path(name)
            server = mod.Adapter(Mock())
            state = server.state()
            self.assertEqual((state['phase'], state['job']), ('failed', job))
            server.tick()
            launch.assert_not_called()

    def test_systemd_notifications(self):
        slam = load_slam()
        with patch.object(slam, 'socket') as socket:
            slam.notify('@manager', b'READY=1')
            slam.notify('/run/notify', b'WATCHDOG=1')
            send = socket.socket.return_value.__enter__.return_value.sendto
            send.assert_any_call(b'READY=1', '\0manager')
            send.assert_any_call(b'WATCHDOG=1', '/run/notify')
        unit = (ROOT/'onboard/as2-onboard.service').read_text()
        for line in ('User=unitree', 'Type=notify', 'Restart=on-failure', 'WatchdogSec=25'):
            self.assertIn(line, unit.splitlines())

    def test_native_save_requires_service_success_and_file(self):
        modules = {name: Mock() for name in ('rclpy','rclpy.serialization','std_srvs.srv',
                    'sensor_msgs.msg','nav_msgs.msg')}
        with patch.dict(sys.modules, modules, profile_as2=load('onboard/profile_as2.py')):
            replay = load('onboard/replay.py')
        node, client = Mock(), Mock()
        future = client.call_async.return_value
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'fastlio.pcd'
            future.done.return_value = False
            with self.assertRaises(TimeoutError):
                replay.save_map(node, client, path)
            future.done.return_value = True
            future.result.return_value = SimpleNamespace(success=False, message='empty')
            with self.assertRaisesRegex(RuntimeError, 'empty'):
                replay.save_map(node, client, path)
            future.result.return_value.success = True
            with self.assertRaisesRegex(RuntimeError, 'did not write'):
                replay.save_map(node, client, path)
            path.write_bytes(b'PCD')
            replay.save_map(node, client, path)

    def test_committed_batches_and_cumulative_preview(self):
        import sqlite3
        import numpy as np
        mod = load_slam()
        with patch.dict(sys.modules, profile_as2=mod.profile_as2):
            preview = load('onboard/preview.py')
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            batches = preview.batches(folder)
            self.assertEqual(next(batches), [])
            for i in range(2):
                db = sqlite3.connect(folder/f'{folder.name}_{i}.db3')
                try:
                    db.executescript('CREATE TABLE messages(id INTEGER PRIMARY KEY,topic_id,data);'
                                     'CREATE TABLE topics(id,name,type);'
                                     'INSERT INTO topics VALUES(1,"cloud","PointCloud2");')
                    db.execute('INSERT INTO messages VALUES(1,1,?)',(bytes([i]),))
                    self.assertEqual(next(batches), [])
                    db.commit()
                    self.assertEqual(next(batches), [(1,'cloud','PointCloud2',bytes([i]))])
                finally:
                    db.close()
            path = folder/'preview.oct'
            snap = preview.Snapshot(path)
            fields = [SimpleNamespace(name=a,offset=j*4,datatype=7,count=1) for j,a in enumerate('xyz')]
            msg = SimpleNamespace(width=3,height=1,row_step=48,point_step=16,fields=fields,is_bigendian=False)
            with patch.object(preview, 'compress', side_effect=[b'first', None, b'coarser']) as encode:
                for i in range(2):
                    snap.next = 0
                    msg.data = np.array([[-1,2,3,11],[np.nan,0,0,0],[4+i,5,6,22]],dtype='<f4').tobytes()
                    snap.receive(msg)
            self.assertEqual([c.args[1] for c in encode.call_args_list], [.06,.06,.12])
            self.assertEqual(path.read_bytes(), b'coarser')
            np.testing.assert_allclose(np.sort(snap.xyz[:,0]), [-1.02,4.02,4.98], atol=1e-5)
            points = np.zeros((4096,4), dtype='<f4')
            points[:,:2] = np.indices((64,64)).reshape(2,-1).T
            msg.width, msg.row_step, msg.data = len(points), points.nbytes, points.tobytes()
            snap.next = 0
            with patch.object(preview, 'compress', return_value=b'large'):
                snap.receive(msg)
            self.assertEqual(len(snap.xyz), 4099)

    def test_preview_file_change_notifies_once_between_status_reports(self):
        board = load_slam()
        with TemporaryDirectory() as tmp:
            board.LATEST = Path(tmp) / 'latest.json'
            adapter = board.Adapter(Mock())
            adapter.job = 'record-0123456789ab'
            adapter.last = dict(phase='recording')
            with patch.object(board, 'Path', return_value=Path(tmp)), patch.object(adapter, 'report') as report:
                adapter.tick()
                report.assert_not_called()
                path = Path(tmp) / (adapter.job + '.oct')
                path.write_bytes(b'new')
                adapter.tick()
                adapter.tick()
                report.assert_called_once_with()
                adapter.last = dict(phase='processing')
                adapter.preview_stamp = None
                adapter.tick()
                report.assert_called_once_with()

    def test_preview_notification_wakes_reader_without_extra_status(self):
        from threading import Event, current_thread
        mod = load('web/as2_slam.py')
        conn = Mock(is_connected=True)
        heartbeat, received = Event(), Event()
        conn.publish.side_effect = lambda *_: heartbeat.set()
        session = mod.SlamSession(conn, lambda: False)
        self.addCleanup(session.close)
        self.assertTrue(heartbeat.wait(1))
        callers = []
        def preview(state):
            callers.append(current_thread())
            received.set()
        session.preview = preview
        state = dict(nonce='0'*16, phase='recording', job='record-0123456789ab', preview=dict(sha='a'*64))
        message = dict(data='AS2MAP ' + json.dumps(state))
        session.receive(message)
        self.assertTrue(received.wait(1))
        self.assertEqual(callers, [session.thread])
        session.receive(message)
        self.assertFalse(session.wake.is_set())
        conn.publish.assert_called_once_with('rt/uslam/client_command', 'as2map/status')

    def test_wireless_preview_is_verified_and_keeps_stop_available(self):
        import base64
        import hashlib
        board = load_slam()
        mod = load('web/as2_slam.py')
        conn = Mock(is_connected=True, source='wifi')
        with patch.object(mod, 'Thread'):
            session = mod.SlamSession(conn, lambda: True)
        with self.assertRaisesRegex(ValueError, '暂停同步'):
            session.send('read/full-map/0')
        self.addCleanup(session.close)
        job = 'record-0123456789ab'
        with TemporaryDirectory() as tmp:
            board.LATEST = Path(tmp)/'latest.json'
            adapter = board.Adapter(lambda text: session.receive(dict(data=text)))
        adapter.job = job
        def send(topic, cmd):
            self.assertEqual(session.action('status')['phase'],'recording')
            adapter.command(cmd)
            for _ in range(6):
                adapter.tick()
        conn.publish.side_effect = send
        raw = (b'<PCL-OCT-COMPRESSED>' + bytes(4) + b'\x01\x01\x00' +
               (86692).to_bytes(8, 'little')).ljust(6*6144-1, b'\0')
        sha = hashlib.sha256(raw).hexdigest()
        with patch.object(adapter,'state',side_effect=lambda:dict(job=job, phase='recording')), \
                patch.object(board.profile_as2,'snapshot',return_value=(sha,raw)):
            adapter.report()
            adapter.snapshots[sha] = b'x'*len(raw)
            session.preview(session.last[1])
            self.assertNotIn('preview',session.action('status'))
            adapter.report(True)
            session.preview(session.last[1])
            self.assertEqual(session.last[1]['preview']['points'], 86692)
            self.assertEqual(session.action('status')['preview'],'pcl:'+base64.b64encode(raw).decode())
            job = 'record-ffffffffffff'
            adapter.report(True)
            self.assertNotIn('preview',session.action('status'))
            self.assertEqual(session.action('stop')['phase'],'closing')

    def test_map_transfer_uses_only_current_pcd_and_retries_at_block(self):
        import numpy as np
        mod = load_slam()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod.LATEST = root/'latest.json'
            fields = 'x y z intensity normal_x normal_y normal_z curvature'
            header = (f'VERSION 0.7\nFIELDS {fields}\nSIZE 4 4 4 4 4 4 4 4\n'
                      'TYPE F F F F F F F F\nCOUNT 1 1 1 1 1 1 1 1\n'
                      'WIDTH 900\nHEIGHT 1\nPOINTS 900\nDATA binary\n').encode()
            records = np.arange(900*8, dtype='<f4').reshape(900,8)
            native = root/'fastlio.pcd'
            native.write_bytes(header + records.tobytes())
            meta = mod.point_map(dict(output=tmp, odom=2, scans=2))
            self.assertFalse((root/'map.pcd').exists())
            self.assertEqual(meta['points'], 900)
            mod.save(mod.LATEST, meta)
            sent = []
            server = mod.Adapter(sent.append)
            server.command(json.dumps('as2map/status'))
            self.assertEqual(json.loads(sent.pop().split(' ', 1)[1])['phase'], 'ready')
            server.command('as2map/read/'+'0'*64+'/0')
            server.tick()
            self.assertFalse(sent)
            for idx in (0,1):
                server.command(json.dumps('as2map/read/'+meta['sha']+'/'+str(idx)))
                server.tick()
            MapTransfer = load('web/as2_slam.py').MapTransfer
            transfer = MapTransfer(meta)
            transfer.receive(sent[1])
            def retry(cmd):
                server.command('as2map/' + cmd)
                server.tick()
                transfer.receive(sent[-1])

            partial = root / 'map.part'
            with self.assertRaises(TimeoutError):
                transfer.download(lambda _: None, partial, timeout=0)
            partial.write_bytes(native.read_bytes()[:meta['block']+5])
            transfer = MapTransfer(meta)
            transfer.download(retry, partial, timeout=0)
            self.assertEqual(partial.read_bytes(), native.read_bytes())
            self.assertEqual(transfer.received, meta['size'])
            partial.write_bytes(bytes(meta['block']))
            transfer = MapTransfer(meta)
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                transfer.download(retry, partial, timeout=0)
            self.assertFalse(partial.exists())

    def test_large_native_pcd_transfer(self):
        import base64, hashlib
        points = 200_001
        raw = (f'FIELDS x y z intensity\nSIZE 4 4 4 4\nTYPE F F F F\nCOUNT 1 1 1 1\n'
               f'WIDTH {points}\nHEIGHT 1\nPOINTS {points}\nDATA binary\n').encode()+bytes(points*16)
        sha = hashlib.sha256(raw).hexdigest()
        mod = load('web/as2_slam.py')
        transfer = mod.MapTransfer(dict(sha=sha, size=len(raw), points=points, block=6144))
        def send(command):
            first = int(command.split('/')[-1])
            for i in reversed(range(first, min(first+6, transfer.count))):
                data = base64.b64encode(raw[i*6144:(i+1)*6144]).decode()
                transfer.receive(f'AS2PCD {sha} {i} {data}')
        with TemporaryDirectory() as tmp:
            key = 'pcd-'+sha
            transfer.download(send, Path(tmp)/(key+'.pcd'), timeout=0)
            with mod.open_map(Path(tmp), key) as stream:
                self.assertEqual(stream.read(), raw)
            (Path(tmp)/(key+'.pcd')).write_bytes(raw[:-1])
            with self.assertRaisesRegex(ValueError, "校验失败"):
                mod.open_map(Path(tmp), key)

    def test_wireless_session_reuses_connection_and_requires_fresh_state(self):
        mod = load('web/as2_slam.py')
        conn = Mock(is_connected=True, source='wifi')
        with patch.object(mod, "Thread"):
            session = mod.SlamSession(conn, lambda: False)
        self.addCleanup(session.close)
        for state in (dict(phase="idle", nonce=1234567890123456), dict(phase="synced", nonce="0"*16)):
            session.receive({"data": "AS2MAP " + json.dumps(state)})
            self.assertEqual(session.action("status")["phase"], "offline")
        with self.assertRaises(ValueError):
            session.action("start")
        for phase, action, nonce in [("idle", "start", "0"*16), ("recording", "stop", "1"*16)]:
            state = json.dumps(dict(phase=phase, nonce=nonce))
            session.receive({"data": {"data": "AS2MAP " + state}})
            self.assertNotIn("nonce", session.action("status"))
            session.action(action)
            conn.publish.assert_called_with("rt/uslam/client_command", f"as2map/{action}/{nonce}")
            with self.assertRaises(ValueError):
                session.action(action)
        conn.source = "ethernet"
        session.send("status")
        conn.publish.assert_called_with("rt/uslam/client_command", "as2map/status")
        with patch.object(mod, "monotonic", return_value=session.last[0] + 9):
            self.assertEqual(session.action("status")["phase"], "offline")
            with self.assertRaises(ValueError):
                session.action("stop")
        self.assertEqual(conn.publish.call_count, 3)

    def test_ros_node_releases_graph_on_failure(self):
        profile = load('onboard/profile_as2.py')
        ros = Mock()
        with patch.dict(sys.modules, rclpy=ros):
            with self.assertRaisesRegex(RuntimeError, "recording"):
                with profile.ros_node("test") as node:
                    raise RuntimeError("recording")
        node.destroy_node.assert_called_once_with()
        ros.shutdown.assert_called_once_with()


    def test_link_loss_requires_heartbeat_and_respects_cancel(self):
        arm = load('onboard/arm.py')
        for beats, expect in [([], False), (['beat']*4, True), (['beat']*4+['cancel'], False)]:
            now = [0]
            path = SimpleNamespace(
                stat=lambda: SimpleNamespace(st_size=min(len(beats), int(now[0]))),
                read_text=lambda: '\n'.join(beats))
            result = arm.wait_for_loss(path, lambda: now[0], lambda dt: now.__setitem__(0,now[0]+dt))
            self.assertEqual(result, expect, beats)

    def test_rosbag2_record_progress_and_stop(self):
        slam = load_slam()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/'record-123456789abc'
            folder.mkdir()
            state = folder.with_suffix('.json')
            cloud, imu = slam.profile_as2.TOPICS
            topics = [(4, imu, 'sensor_msgs/msg/Imu'), (7, cloud, 'sensor_msgs/msg/PointCloud2')]
            with bag_db(folder/(folder.name+'_0.db3'), topics) as db:
                db.execute('INSERT INTO messages(topic_id) VALUES(4),(7),(4)')
                progress = []
                def step(_):
                    row = json.loads(state.read_text())
                    progress.append((row['frames'],row['imu']))
                    if len(progress) == 1:
                        db.execute('INSERT INTO messages(topic_id) VALUES(7),(4)')
                    else:
                        state.with_suffix('.stop').touch()
                proc = Mock(returncode=2)
                proc.poll.return_value = None
                with patch.object(slam.subprocess, 'Popen', return_value=proc) as start, \
                        patch.object(slam.time, 'sleep', side_effect=step), \
                        patch.object(slam.shutil, 'disk_usage', return_value=SimpleNamespace(free=10**10)):
                    slam.record(folder, state)
                self.assertEqual(progress, [(1, 2), (2, 3)])
                self.assertEqual(start.call_args.args[0], ['ros2','bag','record','-s','sqlite3',
                    '--qos-profile-overrides-path', ROOT/'onboard/sensors.yaml','-o',folder,cloud,imu])
                proc.send_signal.assert_called_once_with(signal.SIGINT)
                proc.wait.assert_called_once_with(timeout=15)

    def test_rosbag2_early_exit_and_timeout(self):
        slam = load_slam()
        with patch.object(slam.subprocess,'Popen') as start, patch.object(slam,'LIMIT',0), \
                patch.object(slam.shutil,'disk_usage',return_value=SimpleNamespace(free=10**10)):
            proc = start.return_value
            proc.poll.return_value = 2
            with self.assertRaisesRegex(RuntimeError,'early'):
                slam.record(Path('unused'), Path('unused.json'))
            proc.poll.return_value = None
            proc.wait.side_effect = [subprocess.TimeoutExpired('ros2',15), 1]
            with self.assertRaisesRegex(RuntimeError,'finish closing'):
                slam.record(Path('unused'), Path('unused.json'))
            proc.kill.assert_called_once()

    def test_paced_backpressure(self):
        with patch.dict(sys.modules, profile_as2=load('onboard/profile_as2.py')):
            mod = load('onboard/paced.py')
        self.assertTrue(mod.caught_up(dict(first=1, start=10, end=110, last=119)))
        self.assertFalse(mod.caught_up(dict(first=1, start=10, end=90000110, last=119)))

    def test_only_rotated_files_are_announced(self):
        import tempfile
        profile = load('onboard/profile_as2.py')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertIn('--max-bag-size', profile.record_command(folder, split=True))
            self.assertNotIn('--max-bag-size', profile.record_command(folder))
            with patch('builtins.print') as announce:
                (folder / (folder.name + '_0.db3')).write_bytes(b'first')
                self.assertEqual(profile.sealed_parts(folder, 0), 0)
                announce.assert_not_called()
                (folder / (folder.name + '_1.db3')).touch()
                self.assertEqual(profile.sealed_parts(folder, 0), 1)
                announce.assert_called_once()
                self.assertIn('_0.db3', announce.call_args.args[0])

    def test_stream_clocks_and_rollback(self):
        mod = load('onboard/profile_as2.py')
        seen = {}
        mod.observe(seen, 'cloud', 10, 80, 100)
        mod.observe(seen, 'cloud', 100000010, 1200000080, 100)
        row = seen['cloud']
        mod.finish_stream(row)
        self.assertEqual(row['device_hz'], 10)
        self.assertEqual(row['payload_bytes'], 200)
        self.assertEqual(row['elapsed_difference_s'], 1.1)
        self.assertEqual(row['first_plus_one_s'], 1.2)
        mod.observe(seen, 'cloud', 10, 1300000080, 100)
        mod.finish_stream(row)
        self.assertIsNone(row['elapsed_difference_s'])
        self.assertIsNone(row['first_plus_one_s'])

    def test_workload_peaks_and_system_counters(self):
        mod = load('onboard/profile_as2.py')
        before = dict(t=10, avail=6000*1024, total=7337*1024, cpu=1000, idle=550,
                      swap=0, cache=300, rss=0, pss=0, lio_pss=0, proc=0, rx_errors=10)
        peak = dict(before,t=11,avail=5600*1024,rss=320*1024,pss=233*1024,lio_pss=180*1024,
                    cpu=1600,idle=950,proc=80)
        after = dict(before,t=12,cpu=2200,idle=1450,proc=100,rx_errors=12,cache=300+500*1024)
        with patch.object(mod.os,'sysconf',return_value=100,create=True):
            s = mod.summarize([before,peak,after])
        expected = dict(min_available_mib=5600, peak_pss_mib=233, lio_pss_mib=180,
                        cache_delta_mib=500, process_cpu_cores=.5, cpu_pct=25, udp_buffer_errors=2)
        self.assertEqual({key: s[key] for key in expected}, expected)


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.deploy = load('script/deploy-as2.py')
        self.deploy.subprocess = Mock(spec=subprocess)
        self.run_process = self.deploy.subprocess.run

    def cli(self, *args):
        with patch.object(sys, 'argv', ['deploy', *args]):
            self.deploy.main()

    def test_reject_unsafe_arguments_before_ssh(self):
        invalid = [('replay', '--bag', ['probe02', '../other', 'x; echo hi']),
                   ('record', '--seconds', ['500', '-1'])]
        with patch.object(self.deploy, 'remote') as send, patch('sys.stderr'):
            for action, flag, values in invalid:
                for value in values:
                    with self.subTest(action=action, value=value), self.assertRaises(SystemExit):
                        self.cli(action, flag, value)
            send.assert_not_called()
            self.run_process.assert_not_called()

    def test_ssh_prefers_existing_ethernet_and_does_not_configure_it(self):
        resolve = self.deploy.subprocess.check_output
        resolve.side_effect = ['', '192.168.123.47\n']
        with self.assertRaises(SystemExit):
            self.deploy.remote('uname -m')
        self.run_process.assert_not_called()
        self.deploy.remote('uname -m')
        self.assertIn('-ResolveOnly', resolve.call_args.args[0])
        command = self.run_process.call_args.args[0]
        self.assertIn('BindAddress=192.168.123.47', command)
        self.assertIn('StrictHostKeyChecking=yes', command)

    def test_slam_bootstrap_pins_the_orin_key_on_either_address(self):
        self.deploy.wired_bind = Mock(return_value=['-o', 'BindAddress=192.168.123.99'])
        self.deploy.subprocess.check_output.return_value = '192.168.3.99'
        for dhcp, target in [(True, '192.168.3.4'), (False, '192.168.123.18')]:
            with self.subTest(dhcp=dhcp):
                self.deploy.prepare_slam(dhcp)
                args = self.run_process.call_args.args[0]
                for option in ('StrictHostKeyChecking=yes', 'HostKeyAlias=192.168.123.18',
                               'HostName='+target, 'BatchMode=yes'):
                    self.assertIn(option, args)

    def test_slam_installer_verifies_native_files_before_activation(self):
        self.deploy.wired_bind = Mock(return_value=[])
        with patch.object(self.deploy, 'remote') as remote, patch.object(self.deploy, 'terminal') as terminal:
            self.cli('install-slam')
        self.run_process.assert_called_once()
        self.assertIn('StrictHostKeyChecking=yes', self.run_process.call_args.args[0])
        preflight, verify = [c.args[0] for c in remote.call_args_list]
        activate = terminal.call_args.args[0]
        self.assertIn('command -v systemctl', preflight)
        self.assertIn('sha256sum -c', verify)
        for name in ('activate-slam.sh', 'as2-onboard.service', 'env.sh', 'slam.py', 'sensors.yaml', 'replay.py', 'preview.py'):
            self.assertIn('  '+name+'\n', verify)
        self.assertIn('bash activate-slam.sh', activate)

    def test_upload_allowlist(self):
        self.assertIn('StrictHostKeyChecking=yes',self.deploy.SSH)
        self.assertIn('BatchMode=yes',self.deploy.SSH)
        for name in self.deploy.FILES:
            path = ROOT/'onboard'/name
            self.assertTrue(path.is_file() and not path.is_symlink())
            self.assertIn(path.suffix,('.py','.sh','.yaml','.cpp'))

    def test_paced_capture_and_replay(self):
        self.assertIn('paced.py', self.deploy.FILES)
        with patch.object(self.deploy, 'remote') as send:
            self.cli('paced', '--seconds', '40')
            send.assert_called_once_with('cd ~/as2_platform\nbash current/env.sh paced 40')
            send.reset_mock()
            self.cli('replay', '--bag', 'paced-0123456789ab')
            send.assert_called_once_with('cd ~/as2_platform\nbash current/env.sh replay 30 --bag paced-0123456789ab')

    def test_record_is_bounded(self):
        with patch.object(self.deploy, 'remote') as send:
            self.cli('record', '--seconds', '40')
            send.assert_called_once_with('cd ~/as2_platform\nbash current/env.sh record 40')
