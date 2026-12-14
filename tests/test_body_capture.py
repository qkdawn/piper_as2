"""Offline only. Exercise real SDK serialization and rosbag2 compatibility."""
from pathlib import Path
import sys
import tempfile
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
import profile_as2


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
