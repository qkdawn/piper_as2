"""Temporary Orin home, simulated SSH and actual loopback dashboard routes."""
import contextlib
import io
import json
import unittest

from script.data import as2_storage as tool
from pathlib import Path
import os
import sys
import tempfile
from unittest.mock import patch

from tests.fixtures.as2_fixture import LoopbackCase, webrtc_imports

with webrtc_imports():
    from app.dashboard.dashboard import make_server
    from data.library import storage_api as api


class StorageAPI(LoopbackCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.archive = self.base / "recordings"
        self.key = "record-abcdef123456"
        self.original = self.base / "as2_platform/recordings" / self.key
        self.original.mkdir(parents=True)
        (self.original / "part.db3").write_bytes(b"raw")
        (self.original / "metadata.yaml").write_text("  duration:\n    nanoseconds: 3000000000\n")
        for change in [
            patch.dict(os.environ, HOME=str(self.base), USERPROFILE=str(self.base),
                       AS2_RESOURCE_HOME=str(self.base), AS2_RECORDINGS=str(self.base / "old")),
            patch.object(api.storage, "ARCHIVE", self.archive),
            patch.object(api, "roots", return_value=[self.base]),
            patch.object(api.storage, "ssh", return_value=[sys.executable, "-B", "-"]),
        ]:
            change.start()
            self.addCleanup(change.stop)
        self.serve(make_server(0))

    def test_backup_verify_and_scan(self):
        data = dict(key=self.key)
        endpoint = "/api/storage/recording/"
        self.assertEqual(self.request("/api/storage/scan/orin", {})["details"][self.key]["duration"], 3)
        self.request(endpoint + "verify", data, expected=409)
        self.request(endpoint + "backup", data)
        self.assertEqual(self.request(endpoint + "verify", data)["files"], 2)
        self.assertGreater(self.request("/api/storage/scan/local", {})["rows"][0][0], 0)
        self.request(endpoint + "backup", data, expected=409)
        (self.archive / ("rosbag2_as2_" + self.key) / "part.db3").write_bytes(b"bad")
        self.request(endpoint + "verify", data, expected=409)
        self.assertEqual((self.original / "part.db3").read_bytes(), b"raw")

    def test_download_checks_target_capacity_before_fetch(self):
        with patch.object(api.shutil, "disk_usage") as usage:
            usage.return_value.free = 1
            self.request("/api/storage/recording/backup", dict(key=self.key), expected=409)
        self.assertFalse(self.archive.exists())

    def test_delete_needs_explicit_versioned_selection(self):
        data = dict(key=self.key, version="a" * 64)
        with patch.object(api.storage, "remote", return_value={"removed":self.key}) as remote:
            self.request("/api/storage/delete-selected", data, expected=400)
            remote.assert_not_called()
            data["confirm"] = "permanently-delete-onboard"
            self.request("/api/storage/delete-selected", data)
            remote.assert_called_once_with("delete_selected", self.key, expected=data["version"])

    def test_no_destructive_action_or_arbitrary_path(self):
        for action, body in [("remove", dict(key=self.key)), ("backup", dict(key="../maps")),
                             ("verify", dict(key=self.key, apply=True))]:
            self.request("/api/storage/recording/" + action, body, expected=400)
        self.assertFalse(self.archive.exists())
        self.assertTrue(self.original.is_dir())


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "as2_platform"
        self.key = "record-abcdef123456"
        self.item = self.root / "recordings" / self.key
        self.item.mkdir(parents=True)
        self.file = self.item / "part.db3"
        self.file.write_bytes(bytes(range(256)) * 50)
        (self.item / "metadata.yaml").write_text("bag")
        self.lock = self.root / "logs/acquire.lock"
        self.lock.parent.mkdir()
        self.lock.touch()
        self.archive = self.home / "copies"
        self.copy = self.archive / self.key
        for change in [
            patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                       AS2_RESOURCE_HOME=str(self.home), AS2_RECORDINGS=str(self.home / "old")),
            patch.object(tool, "ssh", return_value=[sys.executable, "-B", "-"]),
        ]:
            change.start()
            self.addCleanup(change.stop)

    def cli(self, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["tool", *args, "--archive", str(self.archive)]), contextlib.redirect_stdout(output):
            tool.main()
        return output.getvalue()

    def test_inventory_backup_and_preview(self):
        self.assertIn(self.key, self.cli())
        self.assertFalse(self.archive.exists())
        self.cli("backup", self.key)
        self.assertEqual(self.file.read_bytes(), (self.copy / self.file.name).read_bytes())
        self.cli("clean", self.key)
        self.assertTrue(self.file.exists())
        with self.assertRaises(ValueError):
            self.cli("backup", self.key)

    def test_transfer_marker_is_not_proof(self):
        local = self.home / "recordings/as2-local"
        local.mkdir(parents=True)
        (local / "transfer.json").write_text(json.dumps({"remote": self.key}))
        (local / "metadata.yaml").write_text("bag")
        (local / "part.db3").write_bytes(b"bad")
        self.assertIn("as2-local", self.cli())
        with self.assertRaises(ValueError):
            self.cli("clean", self.key, "--apply")
        self.assertTrue(self.file.exists())

    def test_unsafe_inputs(self):
        for key in ("../maps", "record-../other", "*", "current"):
            with self.assertRaises(ValueError):
                tool.agent.recording(self.root, key)
        (self.item / "part.db3-wal").touch()
        self.assertIn("SKIP-SQLite", self.cli())
        with self.assertRaises(ValueError):
            tool.agent.snapshot(self.item)

    @unittest.skipUnless(sys.platform == "linux", "Linux acquisition lock and /proc")
    def test_explicit_delete_scoped_to_unchanged_selection(self):
        other = self.item.parent / "record-123456abcdef"
        other.mkdir()
        def version():
            return tool.agent.inventory(self.root, True)["details"][self.key]["version"]
        expected = version()
        self.file.write_bytes(b"updated")
        with self.assertRaises(ValueError):
            tool.agent.worker(self.root, "delete_selected", self.key, expected=expected)
        self.assertTrue(self.file.exists())
        extra = self.item / "other.txt"
        extra.touch()
        with self.assertRaises(ValueError):
            tool.agent.worker(self.root, "delete_selected", self.key, expected=version())
        extra.unlink()
        tool.agent.worker(self.root, "delete_selected", self.key, expected=version())
        self.assertFalse(self.item.exists())
        self.assertTrue(other.exists())
        self.assertFalse(self.copy.exists())

    @unittest.skipUnless(sys.platform == "linux", "Linux acquisition lock and /proc")
    def test_protections_and_verified_cleanup(self):
        import fcntl
        self.cli("backup", self.key)
        hashes = tool.remote("manifest", self.key)
        def remove():
            tool.agent.worker(self.root, "remove", self.key, expected=hashes)
        with self.lock.open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                remove()
        with self.file.open("rb"), self.assertRaises(ValueError):
            remove()
        link = self.item / "other"
        link.symlink_to(self.lock)
        with self.assertRaises(ValueError):
            remove()
        link.unlink()
        self.file.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            remove()
        self.assertTrue((self.item / "metadata.yaml").exists())
        self.file.write_bytes((self.copy / "part.db3").read_bytes())
        self.cli("clean", self.key, "--apply")
        self.assertFalse(self.item.exists())
        self.assertTrue((self.copy / "part.db3").is_file())
        self.assertTrue(self.lock.exists())
