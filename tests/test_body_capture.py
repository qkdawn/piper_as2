"""Offline only. Exercise real SDK serialization and rosbag2 compatibility."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.as2_fixture import require_dds

ROOT = require_dds()
sys.path[:0] = [str(ROOT/d) for d in ("script","web","onboard")]
from body_inventory import inspect
from sensors import record
from sensors.body_record import body_store
from sensors.schema import ROBOT, ros_name
from unitree_sdk2py.idl import default
from rosbags.rosbag2 import Reader
import profile_as2
import paced
import json
from types import SimpleNamespace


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
        types = patch.object(paced, "type_store", return_value=body_store())
        types.start()
        self.addCleanup(types.stop)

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

    def test_native_body_topics_match_sdk(self):
        from ruamel.yaml import YAML
        cmd = profile_as2.record_command(self.root, body=True)
        qos = YAML(typ="safe").load((ROOT/'onboard/sensors.yaml').read_text())
        self.assertEqual(set(cmd[cmd.index(self.root)+1:]), set(qos))
        self.assertEqual(qos['/tf_static']['durability'], 'transient_local')
        for name in samples():
            self.assertEqual(profile_as2.BODY[name[2:]], ros_name(ROBOT[name]))
            self.assertNotIn(name[2:], profile_as2.record_command(self.root))

    def test_onboard(self):
        bag = paced.Bag(self.root/"body-test",True)
        payloads = [b"cloud",b"imu",*samples().values()]
        for j in range(2):
            for idx, raw in enumerate(payloads):
                bag.add(idx,100+j*10+idx,raw)
        bag.close()
        with Reader(bag.folder) as reader:
            self.assertEqual(len(reader.connections), 4)
            self.assertEqual(reader.message_count, 8)
            self.assertEqual([data for _, _, data in reader.messages()], payloads * 2)
        result = inspect(next(bag.folder.glob("*.db3")))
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
