"""Two proxies on one browser-owned channel. No robot or real SSH daemon."""
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

from tests.fixtures.as2_fixture import LoopbackCase, webrtc_imports

with webrtc_imports():
    from app.dashboard.dashboard import make_server
    from communication.webrtc.browser_driver import BrowserConnection
    from communication.webrtc.topics import USLAM_REPORT, USLAM_COMMAND
    from onboard.deployment.common.ssh_service import SSHMultiplexer
    from script.communication.ssh_proxy import connect
    from script.data import storage_wire as wire


class SharedSSH(LoopbackCase):
    def test_crossed_replies_and_independent_close(self):
        self.serve(make_server(0))
        conn = self.app.session.conn = BrowserConnection("192.168.1.96")
        cipher = wire.AESGCM(os.urandom(32))
        self.enterContext(patch.object(wire, "load_key", return_value=cipher))
        service = SSHMultiplexer(Path("."), cipher)

        def client():
            ws = self.enterContext(connect(self.app.server_port))
            self.assertEqual(ws.recv(timeout=2), "ready")
            return ws

        def send(ws, **fields):
            ticket = os.urandom(16)
            ws.send(wire.seal(cipher, wire.SSH_COMMAND, ticket + json.dumps(fields).encode()))
            return ticket

        def exchange(count):
            commands = []
            deadline = time.monotonic() + 2
            while len(commands) < count and time.monotonic() < deadline:
                commands.extend(f["data"] for f in conn.exchange([]) if f.get("topic") == USLAM_COMMAND)
                time.sleep(.005)
            self.assertEqual(len(commands), count)
            replies = [dict(topic=USLAM_REPORT, type="msg", data={"data": reply})
                       for text in reversed(commands) for reply in service.respond(text)]
            conn.exchange(replies)

        def result(ws, ticket):
            packet = wire.unseal(cipher, wire.SSH_REPLY, ws.recv(timeout=2))
            self.assertEqual(packet[:16], ticket)
            return packet[wire.HEADER.size:].decode()

        first, second = client(), client()
        a = send(first, op="open")
        b = send(second, op="open")
        exchange(2)
        left, right = result(first, a), result(second, b)
        self.assertNotEqual(left, right)
        ticket = send(first, op="close", session=left, seq=1)
        exchange(1)
        result(first, ticket)
        first.close()
        self.assertEqual(list(service.sessions), [right])
        ticket = send(second, op="close", session=right, seq=1)
        exchange(1)
        result(second, ticket)
        self.assertFalse(service.sessions)
        self.assertTrue(conn.is_connected)
