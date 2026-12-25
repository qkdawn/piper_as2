from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.fixtures.as2_fixture import webrtc_imports


class EnrollmentTests(unittest.TestCase):
    def test_only_current_request_can_install_pinned_host_and_pairing(self):
        with webrtc_imports():
            from runtime.config import orin_ssh as ssh
            from runtime.config.ssh_enrollment import approve, encode, parse_request

        def public():
            return "ssh-ed25519 " + encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + os.urandom(32))

        with TemporaryDirectory() as root, patch.object(Path, "home", return_value=Path(root)), \
                patch.object(ssh, "pending", None), patch.object(ssh, "local_device", return_value=("", "")), \
                patch.object(ssh, "settings") as settings, patch.object(ssh, "wired_bind") as wired:
            folder = Path(root) / ".ssh"
            folder.mkdir()
            login, host, secret = public(), public(), os.urandom(32)
            (folder / "alice").touch()
            (folder / "alice.pub").write_text(login + " alice")
            settings.side_effect = lambda: dict(
                hostname=ssh.BOARD if (folder / "config").exists() else "as2-edu",
                user="unitree", port="22", identityfile=str(folder / "alice"))

            def issue():
                request = ssh.setup("enroll", "alice")
                recipient, key = parse_request(request["code"])
                self.assertEqual(login, key)
                return approve(recipient, key, host, secret)

            old, current = issue(), issue()
            with self.assertRaises(ValueError):
                ssh.setup("accept", "alice", approval=old)
            known = folder / "as2_edu_known_hosts"
            self.assertFalse(known.exists())
            other = ssh.BOARD + " " + public()
            known.write_text(other)
            with self.assertRaises(ValueError):
                ssh.setup("accept", "alice", approval=current)
            self.assertEqual(known.read_text(), other)
            self.assertFalse((folder / "config").exists())
            known.unlink()
            result = ssh.setup("accept", "alice", approval=current)
            self.assertTrue(result["paired"] and result["valid"])
            self.assertEqual(known.read_text().strip(), ssh.BOARD + " " + host)
            self.assertIn("IdentityFile ~/.ssh/alice", (folder / "config").read_text())
            self.assertEqual((Path(root) / ".config/as2/ssh.key").read_bytes(), secret)
            with self.assertRaises(ValueError):
                ssh.setup("accept", "alice", approval=current)
            wired.assert_not_called()
