"""Offline only. Exercise real SDK serialization and both SQLite writers."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/d) for d in ("script","web","onboard")]
try:
    from body_inventory import inspect
    from sensors import record
    from sensors.body_record import body_store
    from sensors.schema import ROBOT, ros_name
    from unitree_sdk2py.idl import default
    from rosbags.rosbag2 import Reader
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("Requires DDS environment") from exc
with patch.dict(sys.modules, yaml=SimpleNamespace(safe_dump=json.dumps)):
    import paced


def samples():
    low = default.unitree_hg_msg_dds__LowState_()
    sport = default.unitree_go_msg_dds__SportModeState_()
    low.tick = 500
    low.imu_state.quaternion[0] = 1.
    sport.imu_state.quaternion[0] = 1.
    low.motor_state[3].q = .25
    sport.position[0] = 1.5
    sport.foot_force[1] = 10
    return {"rt/lf/lowstate":low.serialize(), "rt/lf/sportmodestate":sport.serialize()}


class CaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_task_transfer_recovers_and_only_publishes_verified_bags(self):
        from hashlib import sha256
        from sensors.tasks import download
        from sensors.bags import recording_path

        name = "as2-20261214T091212-000000Z"
        bag = paced.Bag(self.root/name, body=True, task=True)
        for i in range(4):
            bag.add(i%2, i+100, b"raw")
        bag.close()
        local = self.root/"local"
        files = [(bag.folder/f).read_bytes() for f in (name+".db3", "metadata.yaml")]
        state = dict(name=name, files=[[len(b), sha256(b).hexdigest()] for b in files])
        def broken(i, offset):
            yield files[i][:300]
            raise ConnectionError()
        with self.assertRaises(ConnectionError):
            download(state, local, broken, lambda n: None)
        self.assertFalse((local/name).exists())
        offsets = []
        def resume(i, offset):
            offsets.append(offset)
            yield files[i][offset:]
        download(state, local, resume, lambda n: None)
        self.assertEqual(offsets, [300, 0])
        self.assertEqual(recording_path(name, local).read_bytes(), files[0])
        download(state, local, resume, lambda n: None)
        self.assertEqual(offsets, [300, 0])
        state["files"][0][1] = "0"*64
        with self.assertRaisesRegex(ValueError, "校验"):
            download(state, local, resume, lambda n: None)
        self.assertTrue(recording_path(name, local).exists())

    def test_zenoh_chunk_and_status(self):
        from sensors.task_link import BLOCK, query, serve, session
        import socket
        import subprocess
        import time
        interpreter = ROOT/".venv-webrtc"/("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        if not interpreter.is_file():
            self.skipTest("Pairing needs the deployment environment")
        subprocess.run([str(interpreter), "-B", "-c",
                        "from pathlib import Path;import runpy,sys;"
                        "runpy.run_path(sys.argv[1])['pair'](Path(sys.argv[2]),['127.0.0.1'])",
                        str(ROOT/"script/setup-task-link.py"), str(self.root)],check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        block = bytes(range(256))*(BLOCK//256)
        def handler(action, *args):
            if action == "status":
                return {"phase":"ready"}
            if action == "read" and args == ("sample",0,BLOCK):
                return block
            raise ValueError("invalid range")
        with session(self.root/"server","127.0.0.1",port=port) as srv:
            handle = serve(srv,handler)
            with session(self.root/"client","127.0.0.1","127.0.0.1",port) as client:
                deadline = time.monotonic()+3
                while True:
                    try:
                        self.assertEqual(json.loads(query(client,"status")),{"phase":"ready"})
                        break
                    except ConnectionError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(.05)
                self.assertEqual(query(client,"read","sample",0,BLOCK),block)
                with self.assertRaisesRegex(ValueError,"invalid range"):
                    query(client,"read","sample",0,-1)
            handle.undeclare()

    def test_task_commands_require_wifi_and_typed_arguments(self):
        from sensors.tasks import Tasks
        tasks = Tasks()
        with self.assertRaises(ValueError):
            tasks.action({"action":"start","seconds":10,"body":True})
        tasks.paired = True
        with patch.object(tasks, "request") as request:
            for n in (0, True, "10", 3601):
                with self.assertRaises(ValueError):
                    tasks.action({"action":"start","seconds":n,"body":True})
            request.assert_not_called()
            tasks.action({"action":"start","seconds":10,"body":False})
            self.assertEqual(request.call_args.args[-2:], (10,0))

    def test_web(self):
        raw = samples()
        with patch.object(record,"DATA",self.root):
            writer = record.Recorder()
            writer.start(list(raw))
            for i,(topic,data) in enumerate(raw.items()):
                writer.push(topic,data,100+i)
            writer.stop()
            self.assertEqual(writer.detail["error"],"")
            self.assertEqual(writer.detail["written"],2)
            folder = self.root/writer.detail["dataset"]
            with Reader(folder) as reader:
                got = {}
                for c, _, data in reader.messages():
                    self.assertEqual(c.msgtype,ros_name(ROBOT["rt"+c.topic]))
                    self.assertEqual(data,raw["rt"+c.topic])
                    got[c.topic] = body_store().deserialize_cdr(data,c.msgtype)
                self.assertEqual(got["/lf/lowstate"].motor_state[3].q,.25)
                self.assertEqual(got["/lf/sportmodestate"].position[0],1.5)
            result = inspect(next(folder.glob("*.db3")))
            self.assertFalse(result["missing"])
            self.assertEqual(result["streams"]["/lf/sportmodestate"]["invalid_stamps"],1)
            self.assertEqual(result["streams"]["/lf/sportmodestate"]["nonzero_force_samples"],1)
            self.assertFalse(result["clock_alignment_verified"])

    def test_onboard(self):
        bag = paced.Bag(self.root/"body-test",True)
        payloads = [b"cloud",b"imu",*samples().values()]
        for j in range(2):
            for idx, raw in enumerate(payloads):
                bag.add(idx,100+j*10+idx,raw)
        bag.close()
        info = json.loads((bag.folder/"metadata.yaml").read_text())["rosbag2_bagfile_information"]
        self.assertEqual(len(info["topics_with_message_count"]),4)
        self.assertEqual(info["message_count"],8)
        result = inspect(bag.folder/bag.filename)
        self.assertEqual(result["streams"]["/lf/lowstate"]["tick_discontinuities"],1)
        self.assertEqual(result["streams"]["/lf/sportmodestate"]["invalid_stamps"],2)

    def test_missing_body(self):
        bag = paced.Bag(self.root/"partial",True)
        for i in range(4):
            bag.add(i%2,100+i,b"x")
        with self.assertRaisesRegex(ValueError,"missing required"):
            bag.close()
        self.assertTrue((bag.folder/"metadata.yaml").exists())

    def test_body_subscriptions_and_raw_clocks(self):
        from contextlib import redirect_stdout
        import io
        import struct
        from unittest.mock import Mock

        sub = {}
        now = [0]
        node = Mock()
        state = samples()

        def subscribe(kind, name, callback, qos, raw):
            self.assertTrue(raw)
            sub[name] = callback
            return name

        def spin(node, timeout_sec):
            now[0] += 100_000_000
            for name, cb in list(sub.items()):
                if name in paced.TOPICS:
                    cb(b"\x00\x01\x00\x00"+struct.pack("<iI", *divmod(now[0],10**9)))
                elif "rt"+name in state:
                    cb(state["rt"+name])

        node.create_subscription.side_effect = subscribe
        node.destroy_subscription.side_effect = sub.pop
        fake = Mock()
        fake.create_node.return_value = node
        fake.ok.side_effect = lambda: now[0] < 2_000_000_000
        fake.spin_once.side_effect = spin
        mods = {"rclpy": fake, "rclpy.qos": Mock(), "sensor_msgs.msg": Mock(),
                "rosidl_runtime_py.utilities": Mock()}
        clock = SimpleNamespace(monotonic_ns=lambda:now[0],time_ns=lambda:now[0]+100)
        output = io.StringIO()
        with patch.dict(sys.modules, mods), patch.object(paced,"time",clock), patch.object(paced.signal,"signal"), redirect_stdout(output):
            paced.main(self.root/"body",True)
        stats = json.loads(output.getvalue())
        self.assertGreater(stats["cloud"]["count"],1)
        for name in paced.BODY:
            self.assertEqual(stats[name]["clock"],"arrival_only")
            self.assertNotIn("device_hz",stats[name])
        self.assertIn("/tf_static",sub)
        node.create_publisher.assert_not_called()
