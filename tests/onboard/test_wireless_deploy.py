"""Deployment boundaries without an SSH connection or a robot."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from script.deployment import releases


class ReleaseTransport(unittest.TestCase):
    def test_only_missing_files_are_sent_but_entire_release_is_verified(self):
        with TemporaryDirectory() as tmp:
            files = [Path(tmp) / name for name in ("cbf.py", "cbf_preview.py")]
            for path in files:
                path.write_text(path.name)
            remote, scp = Mock(return_value="cbf.py\n"), Mock()
            opts = ["-o", "ProxyCommand=paired"]
            with patch.object(releases, "credentials", return_value="check-pairing"):
                releases.publish("cbf", files, opts, remote, scp)
            scp.assert_called_once_with([files[0]], unittest.mock.ANY, opts)
            prepare, commit = remote.call_args_list
            self.assertIn("check-pairing", prepare.args[0])
            self.assertIn(releases.manifest(files), commit.args[0])
            self.assertIn("systemd-run --user", commit.args[0])
            self.assertIn("NoNewPrivileges=yes", commit.args[0])
            self.assertLess(commit.args[0].index("sha256sum --quiet"), commit.args[0].index("systemctl --user restart"))

    def test_upload_failure_never_submits_job(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cbf.py"
            path.write_bytes(b"sample")
            remote = Mock(return_value="cbf.py\n")
            with self.assertRaises(ConnectionError):
                releases.publish("cbf", [path], None, remote, Mock(side_effect=ConnectionError))
            self.assertEqual(remote.call_count, 1)
            self.assertTrue(remote.call_args.kwargs["capture"])

    def test_unpaired_wireless_rollback_does_not_contact_device(self):
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            remote = Mock()
            with self.assertRaises(SystemExit):
                releases.publish("nav-rollback", (), ["-o", "ProxyCommand=paired"], remote, Mock())
            remote.assert_not_called()
