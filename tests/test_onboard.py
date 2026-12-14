"""Offline tests. No ssh or live ROS graph."""
import importlib.util
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location('local_test_module', ROOT/path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OnboardTests(unittest.TestCase):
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
            self.assertEqual(result, expect)

    def test_paced_writer_and_backpressure(self):
        import tempfile
        import sqlite3
        profile = load('onboard/profile_as2.py')
        with patch.dict(sys.modules, profile_as2=profile, yaml=SimpleNamespace(safe_dump=str)):
            mod = load('onboard/paced.py')
        self.assertTrue(mod.caught_up(dict(first=1, start=10, end=110, last=119)))
        self.assertFalse(mod.caught_up(dict(first=1, start=10, end=90000110, last=119)))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/'paced-test'
            bag = mod.Bag(folder)
            for i in range(4):
                bag.add(i%2, 100+i, bytes([i]))
            bag.close()
            self.assertTrue((folder/'metadata.yaml').is_file())
            db = sqlite3.connect(folder/bag.filename)
            try:
                self.assertEqual(db.execute('SELECT count(*) FROM messages').fetchone(), (4,))
            finally:
                db.close()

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
        self.assertEqual(s['min_available_mib'],5600)
        self.assertEqual(s['peak_pss_mib'],233)
        self.assertEqual(s['lio_pss_mib'],180)
        self.assertEqual(s['cache_delta_mib'],500)
        self.assertEqual(s['process_cpu_cores'],.5)
        self.assertEqual(s['cpu_pct'],25)
        self.assertEqual(s['udp_buffer_errors'],2)

    def test_reject_unsafe_arguments_before_ssh(self):
        mod = load('script/deploy-as2.py')
        with patch.object(mod,'remote') as send, patch('sys.stderr'):
            for opts in [['replay','--bag','../other'], ['replay','--bag','x; echo hi'],
                         ['record','--seconds','500'],['record','--seconds','-1']]:
                with patch.object(sys,'argv',['deploy',*opts]), self.assertRaises(SystemExit):
                    mod.main()
            send.assert_not_called()

    def test_ssh_prefers_existing_ethernet_and_does_not_configure_it(self):
        mod = load('script/deploy-as2.py')
        with patch('subprocess.check_output', side_effect=['', '192.168.123.47\n']) as resolve, \
                patch('subprocess.run') as run:
            with self.assertRaises(SystemExit):
                mod.remote('uname -m')
            run.assert_not_called()
            mod.remote('uname -m')
            self.assertIn('-ResolveOnly', resolve.call_args.args[0])
            command = run.call_args.args[0]
            self.assertIn('BindAddress=192.168.123.47', command)
            self.assertIn('StrictHostKeyChecking=yes', command)

    def test_bridge_release_checks_each_file_before_activation(self):
        import tempfile
        mod = load('script/deploy-as2.py')
        with tempfile.TemporaryDirectory() as directory, patch.object(mod, 'wired_bind', return_value=[]), \
                patch.object(mod, 'remote') as remote, patch('subprocess.run') as run:
            files = [Path(directory)/name for name in ('bridge.py', 'dds.json5')]
            for item in files:
                item.write_bytes(b'test')
            with patch.object(mod, 'bridge_package', return_value=files):
                mod.install_bridge()
            command = remote.call_args.args[0]
            manifest = command.split("<<'EOF'\n")[1].split('\nEOF')[0].splitlines()
            self.assertEqual([line.split()[1] for line in manifest], [p.name for p in files])
            self.assertLess(command.index('sha256sum -c'), command.index('bash bridge-ros.sh check'))
            self.assertIn('StrictHostKeyChecking=yes', run.call_args.args[0])

    def test_autonomous_capture_state_and_sync_receipt(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, fcntl=Mock()):
            task = load("onboard/task.py")
            task.HOME = Path(tmp)
            task.STATE = task.HOME/"task.json"
            task.ROOT = task.HOME/"recordings"
            task.ROOT.mkdir()
            (task.HOME/"logs").mkdir()
            name = "as2-20261214T000000-000001Z"
            def fake_record(folder, body, progress):
                folder.mkdir()
                seen = {"cloud":{"count":5,"payload_bytes":40},"imu":{"count":12,"payload_bytes":30}}
                self.assertFalse(progress(seen))
                task.command("stop", name)
                self.assertTrue(progress(seen))
                (folder/(name+".db3")).write_bytes(b"bag")
                (folder/"metadata.yaml").write_text("meta")
            clock = iter([0.,1.,2.,2.1])
            with patch.dict(sys.modules, paced=SimpleNamespace(main=fake_record)), \
                    patch.object(task,"RESERVE",0), patch.object(task.time,"monotonic",side_effect=clock), \
                    patch.object(task.subprocess,"run",return_value=SimpleNamespace(returncode=0)), \
                    patch("builtins.print"):
                task.start(name,10,"0")
                task.capture(name)
                ready = task.status()
                self.assertEqual((ready["phase"],ready["frames"],ready["imu"]),("ready",5,12))
                with self.assertRaises(ValueError):
                    task.start("as2-20261214T000000-000002Z",10,"0")
                task.command("ack",name)
                self.assertEqual(task.status()["phase"],"synced")
                self.assertTrue((task.ROOT/name/"metadata.yaml").exists())

    def test_upload_allowlist(self):
        mod = load('script/deploy-as2.py')
        self.assertIn('StrictHostKeyChecking=yes',mod.SSH)
        self.assertIn('BatchMode=yes',mod.SSH)
        for name in mod.FILES:
            path = ROOT/'onboard'/name
            self.assertTrue(path.is_file() and not path.is_symlink())
            self.assertIn(path.suffix,('.py','.sh','.yaml'))

    def test_record_is_bounded(self):
        mod = load('script/deploy-as2.py')
        with patch.object(mod,'remote') as send, patch.object(sys,'argv',['deploy','record','--seconds','40']):
            mod.main()
            send.assert_called_once_with('cd ~/as2_platform\nbash current/env.sh record 40')
