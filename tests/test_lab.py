from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from lab.control import Lab


class LabTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t, self.seq = 10., 0
        self.lab = Lab(Path(tmp.name)/"maps.json", lambda:self.t, lambda:self.t)
        self.a, self.b = [self.lab.request(dict(op="join", name=n))[1] for n in ("A", "B")]
        self.cmd("acquire")

    def cmd(self, op, who=None, expect=200, **kw):
        self.seq += 1
        data = dict(op=op, token=(who or self.a)["token"], generation=self.lab.generation,
                    seq=self.seq, sent_ms=self.t*1000, version=self.lab.maps.active)
        data.update(kw)
        code, s = self.lab.request(data)
        self.assertEqual(code, expect, s.get("error"))
        return s

    def test_exclusive_authority_and_epoch(self):
        self.cmd("acquire", self.b, 409)
        self.cmd("goal", self.b, 409, name="b", point=[5, 5], yaw=0)
        self.cmd("input", source="policy", velocity=[1., 0, 0])
        self.cmd("input", expect=409, source="nav2", velocity=[1., 0, 0])
        old = self.lab.generation
        self.t += .2
        s = self.cmd("handoff", to=self.b["id"])
        self.assertEqual(s["owner"], self.b["id"])
        self.assertEqual(s["source"], "idle")
        self.assertNotIn(self.b["token"], str(s))
        self.cmd("heartbeat", expect=409, generation=old)
        self.cmd("release", self.b)
        self.cmd("acquire")
        self.cmd("pause", expect=409, generation=old)
        self.cmd("input", expect=409, source="browser", velocity=[0]*3, sent_ms=0)
        self.cmd("heartbeat")
        self.cmd("pause", expect=409, seq=1)
        self.t += 3
        self.assertIsNone(self.lab.request()[1]["owner"])

    def test_vr_lock_and_reconnect(self):
        from test_quest import sample
        def vr(frame, expect=200, **opts):
            self.t += .05
            return self.cmd("input", expect=expect, source="quest", packet=sample(frame, **opts))
        vr(1)
        vr(2, right=dict(squeeze=1))
        s = vr(3, right=dict(squeeze=1, pos=[0, .1, 0]))
        arm = s["quest"]["arms"][0]
        self.assertEqual(arm["xyz_m"], [0, 0, .1])
        self.assertIsNone(vr(4, 409, state="VISIBLE")["owner"])
        self.cmd("acquire")
        s = vr(5, right=dict(squeeze=1, pos=[0, .3, 0]))
        self.assertEqual(s["quest"]["arms"][0], arm)
        self.assertEqual(s["quest"]["engaged"], [])
        self.assertIsNone(vr(6, 409, left=dict(tracked=False), right=dict(valid=False))["owner"])

    def test_shutdown_finalizes_recording(self):
        self.cmd("record")
        self.lab.close()
        self.lab.close()
        self.assertIsNone(self.lab.owner)
        self.assertFalse(self.lab.episodes.active)
        self.assertEqual(len(list(self.lab.episodes.dir.glob("*.json"))), 1)
        self.cmd("heartbeat", expect=503)

    def test_record_export_and_secret_exclusion(self):
        import json
        import numpy as np
        import subprocess
        from test_quest import sample
        from lab.episodes import Episodes, training_arrays
        self.cmd("record")
        self.cmd("goal", expect=409, name="A", point=[3, 3], yaw=0)
        self.cmd("input", source="quest", packet=sample(1, extra="never-export"))
        self.t += .05
        self.cmd("input", source="quest", packet=sample(2, right=dict(squeeze=1)))
        self.t += .05
        self.cmd("input", source="quest", packet=sample(3, right=dict(squeeze=1, pos=[0,.2,0])))
        self.cmd("finish")
        store = Episodes(self.lab.episodes.dir)
        doc = store.latest()
        self.assertNotIn(self.a["token"], json.dumps(doc))
        self.assertNotIn("never-export", json.dumps(doc))
        self.assertEqual(len(doc["frames"]), 5)
        npz = store.dir / "fixture.npz"
        script = Path(__file__).resolve().parents[1] / "script/export-demo.py"
        subprocess.run([sys.executable, "-B", str(script), str(next(store.dir.glob("*.json"))), str(npz)],
                       check=True, capture_output=True)
        with np.load(npz, allow_pickle=False) as data:
            self.assertEqual(data["piper"].shape, (5,8))
            self.assertEqual(data["piper"][-1,2], .2)
            self.assertFalse(data["velocity_mask"][0])
        doc["frames"][-1]["t"] = -1
        with self.assertRaises(ValueError):
            training_arrays(doc)
        self.cmd("record")
        self.t += 3
        self.assertFalse(self.lab.request()[1]["recording"]["active"])
        self.assertEqual(store.latest()["frames"][-1]["op"], "grant")

    def test_preview_takeover_disconnect_and_arrival(self):
        name = "实验台前"
        self.cmd("start", expect=409, name=name)
        s = self.cmd("preview", name=name)
        self.t += .4
        self.assertEqual(s["pose"], self.lab.request()[1]["pose"])
        self.cmd("start", name=name)
        self.t += .4
        self.cmd("input", expect=409, source="browser", velocity=[0]*3)
        s = self.cmd("takeover")
        self.assertEqual(s["phase"], "paused")
        self.cmd("input", source="browser", velocity=[0, 1, 0])
        self.t += .2
        s = self.cmd("pause")
        self.assertNotEqual(s["pose"][:2], [5, 6])
        s = self.cmd("resume")
        self.assertEqual(s["plans"], 2)
        self.assertEqual(s["preview"]["points"][0], self.lab.cell())
        self.t += 3
        s = self.lab.request()[1]
        self.assertEqual(s["phase"], "paused")
        self.assertEqual(s["goal"]["name"], name)
        self.cmd("acquire", self.b)
        self.cmd("new", self.b, 409, name="other")
        self.cmd("resume", self.b)
        for _ in range(200):
            self.t += .2
            s = self.cmd("heartbeat", self.b)
            if s["phase"] == "arrived":
                break
        self.assertEqual(s["phase"], "arrived")
        self.assertEqual(s["pose"][:2], [41, 20])
        self.assertAlmostEqual(s["pose"][2], 1.57079632679, places=5)

    def test_unknown_pose_and_old_version_and_input_expiry(self):
        self.cmd("localize", valid=False)
        self.cmd("preview", expect=409, name="入口")
        self.cmd("localize", valid=True)
        old = self.lab.maps.active
        self.cmd("new", name="第二场景")
        self.cmd("preview", version=old, name="入口", expect=409)
        self.cmd("input", source="nav2", velocity=[1, 0, 0])
        self.t += .1
        moving = self.cmd("heartbeat")
        self.t += .3
        stale = self.cmd("heartbeat")
        self.assertEqual(stale["source"], "idle")
        self.assertEqual(moving["pose"], stale["pose"])
        self.cmd("input", expect=409, source="nav2", velocity=[float("nan"), 0, 0])
        self.cmd("obstacle", point=[41, 20])
        self.cmd("preview", expect=409, name="实验台前")
