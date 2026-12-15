"""Offline activity catalog, independent of travel commands and raw recordings."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.as2_fixture import LoopbackCase, isolated_dashboard, running

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
from runtime_config import DDS_PYTHON
from sensors import activities


class Activities(LoopbackCase):
    def test_mapping_is_idempotent_and_links_the_saved_version(self):
        state = dict(id="a"*32, started_at="2026-12-11T08:00:00+00:00", finished_at="2026-12-11T08:00:17+00:00",
                     phase="saved", source="record-"+"1"*12, resolution=.05, sceneId="site-1", sceneName="东门",
                     version="b"*64, algorithm="ICP", params={"gridSize": 1200}, frame="map", origin="real")
        with TemporaryDirectory() as home, patch("resource_store.HOME", Path(home)):
            activities.record_mapping(dict(state, phase="running"))
            activities.record_mapping(dict(state, recordOnly=True))
            self.assertEqual(activities.read()["items"], [])
            activities.record_mapping(state)
            activities.record_mapping(state)
            activities.record_mapping(dict(state, id="f"*32, phase="error", version=None))
            error, saved = activities.read()["items"]
            self.assertNotIn("mapId", error)
            self.assertEqual(error["status"], "failed")
            self.assertEqual(saved["mapId"], state["id"])
            self.assertEqual(saved["source"], state["source"])
            self.assertEqual(saved["seconds"], 17)
            self.assertEqual(saved["params"], {"gridSize": 1200, "resolution": .05})
            self.assertEqual(saved["version"], state["version"])
            self.assertEqual(saved["scene"], "东门")

    @unittest.skipUnless(DDS_PYTHON.is_file() and (ROOT / ".cache/sdk2py").is_dir(), "Requires DDS runtime")
    def test_loopback_crud_and_provenance(self):
        url = "/sensors/activities"
        with TemporaryDirectory() as home, patch.dict(os.environ, AS2_RESOURCE_HOME=home):
            with running(isolated_dashboard()) as self.app:
                self.assertEqual(self.request(url), {"items": []})
                session = dict(mode="manual", origin="real", seconds=3, created=10000, status="completed")
                self.request(url, dict(op="record", item=session), Origin=None, expected=403)
                self.request(url, dict(op="record", item=dict(session, speedMax=2)), expected=400)
                real = self.request(url, dict(op="record", item=session))
                sim = dict(session, origin="sim", scene="实验场", sceneId="arena", track=[[0, 0], [1, 0]])
                self.request(url, dict(op="record", item=sim), expected=400)
                sim.update(version="3"*64, frame="map", source="sim-"+"c"*32)
                archive = self.request(url, dict(op="record", item=sim))
                self.assertEqual(archive["mapId"], "slam-"+sim["version"])
                ids = [real["id"], archive["id"]]
                self.request(url, dict(op="classify", ids=ids, origin="sim", sceneId="site-2", scene="车间"))
                self.request(url, dict(op="rename", ids=ids[:1], name="门口遥控"))
                self.request(url, dict(op="trash", ids=[ids[0], "act-"+"9"*32]), expected=400)
                self.request(url, dict(op="trash", ids=ids))
                self.request(url, dict(op="purge", ids=ids), expected=400)
            with running(isolated_dashboard()) as self.app:
                rows = self.request(url)["items"]
                self.assertTrue(all(item["deleted"] for item in rows))
                self.assertEqual([r["scene"] for r in rows], ["实验场", "车间"])
                self.request(url, dict(op="restore", ids=ids[:1]))
                self.request(url, dict(op="purge", ids=ids[1:], confirm=ids[1:]))
                [item] = self.request(url)["items"]
                self.assertEqual((item["name"], item["origin"], item["deleted"]), ("门口遥控", "real", 0))
                self.assertFalse((Path(home)/"simulations").exists())
