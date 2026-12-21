"""Lost uSLAM replies must never duplicate bytes in the SSH stream."""
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

from onboard.deployment.common.ssh_service import SSHMultiplexer, SSHService


class SSHStream(unittest.TestCase):
    def test_retry_replays_reply_without_resending_or_consuming_more(self):
        service = SSHService(Path("."), None)
        client, daemon = socket.socketpair()
        with client, daemon, patch.object(socket, "create_connection", return_value=client) as connect:
            daemon.sendall(b"first")
            request = dict(op="exchange", turn=1, block="YWJj")
            self.assertEqual(service.read(request), (6, b"\0first"))
            connect.assert_called_once_with(("127.0.0.1", 22), timeout=3)
            daemon.sendall(b"next")
            self.assertEqual(service.read(request), (6, b"\0first"))
            self.assertEqual(daemon.recv(32), b"abc")
            self.assertEqual(service.read(dict(request, turn=2, block="")), (5, b"\0next"))
            service.expires = 0
            mux = SSHMultiplexer(Path("."), None)
            mux.sessions["expired"] = service
            mux.expire()
            self.assertFalse(mux.sessions)
            self.assertEqual(daemon.recv(32), b"")
