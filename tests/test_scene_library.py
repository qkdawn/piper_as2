"""Scene assets remain local, versioned, read-only and independent from the live robot."""

import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import Mock, patch

from tests.as2_fixture import LoopbackCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from navigation import Console
from lab import scenes


class SceneCatalogTests(LoopbackCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp).resolve()
        self.enterContext(patch.object(scenes, "BUILT", self.root))
        self.site = self.root / "test-mine"
        self.site.mkdir()
        files = {"world.glb": b"mesh", "walls.bin": b"private", "height.bin": b"grid"}
        for name, data in files.items():
            (self.site / name).write_bytes(data)
        meta = dict(
            id=self.site.name,
            name="Test",
            terrain={"res": 0.05},
            hashes={name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        )
        self.version = meta["version"] = hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest()
        (self.site / "scene.json").write_text(json.dumps(meta))
        self.runner = self.serve(Console(0)).navigation
        self.runner.indoor = self.root / "local" / "arena"

    def command(self, op, expected=200, **args):
        return self.request(
            "/api/control",
            dict(
                op=op, run=self.runner.run, revision=self.runner.revision, sent_ms=time.time() * 1000, **args
            ),
            expected=expected,
        )

    def test_only_versioned_viewer_files_are_served(self):
        indoor, levels, mine = self.request("/api/scenes")["scenes"]
        self.assertEqual(levels["id"], "levels")
        self.assertEqual(max(p[2] for p in levels["geometry"]["decks"][0]), 2.7)
        self.request("/api/scenes/levels/world.glb", expected=404)
        self.assertEqual((indoor["id"], mine["id"]), ("arena", "test-mine"))
        self.assertEqual(self.request(mine["model"]), b"mesh")
        self.assertEqual(self.request(mine["terrain"]["url"]), b"grid")
        for path in ("world.glb?v=stale", "walls.bin", "scene.json", "unknown"):
            self.request("/api/scenes/test-mine/" + path, expected=404)
        (self.site / "world.glb").write_bytes(b"changed")
        self.request(mine["model"], expected=404)
        (self.site / "scene.json").write_text("{}")
        self.assertEqual(len(self.request("/api/scenes")["scenes"]), 2)

    def test_deck_accepts_teaching_without_a_preset_survey(self):
        self.command("scene", scene="levels")
        self.command("rebuild", expected=409)
        with patch.object(self.runner, "start") as start:
            self.command("teach")
            start.assert_called_once_with(True, manual=False, mode="teach")
        with self.assertRaises(ValueError):
            scenes.Levels("stale")

    def test_switch_clears_old_frames_and_rejects_cross_scene_actions(self):
        for bad in ("../test-mine", "room/arena", None, "missing"):
            self.command("scene", 409, scene=bad)
        self.runner.frame.update(map={"old": True})
        self.command("scene", scene="test-mine")
        frame = self.request("/api/state")
        self.assertEqual(frame["sceneVersion"], self.version)
        self.assertNotIn("map", frame)
        self.assertFalse(frame["active"])
        with patch.object(self.runner, "worker", Mock()) as process:
            self.runner.frame.update(phase="mapping", manualMapping=False)
            self.command("scene", 409, scene="arena")
            self.command("save_map", 409)
            move = dict(vx=0.15, vy=0.0, wz=0.0, gait="walk", down=False)
            self.command("drive", 409, **move)
            self.runner.frame["manualMapping"] = True
            self.command("save_map", 409)
            self.command("plan", 409, x=0.0, y=0.0, yaw=0.0)
            self.command("drive", **move)
            self.command("pause")
            self.runner.frame["map"] = dict(w=1, h=1)
            self.command("save_map")
            self.assertEqual(
                [json.loads(c.args[0])["op"] for c in process.stdin.write.call_args_list],
                ["drive", "pause", "save_map"],
            )
        self.command("scene", scene="arena")
        self.assertEqual(self.request("/api/state")["scene"], "arena")
        self.assertEqual(self.runner.work, self.runner.indoor)
