"""Two proxies on one independent SDK channel. No robot or real SSH daemon."""
import json
import os
from pathlib import Path
from queue import Queue
from unittest.mock import patch

from tests.fixtures.as2_fixture import FakeAS2, LoopbackCase, webrtc_imports

with webrtc_imports():
    from script.communication.ssh_peer import PeerServer, route
    from communication.webrtc.topics import USLAM_REPORT, USLAM_COMMAND
    from onboard.deployment.common.ssh_service import SSHMultiplexer
    from script.communication.ssh_proxy import connect
    from script.data import storage_wire as wire


class SharedSSH(LoopbackCase):
    def test_crossed_replies_and_independent_close(self):
        cipher = wire.AESGCM(os.urandom(32))
        self.enterContext(patch.object(wire, "load_key", return_value=cipher))
        service = SSHMultiplexer(Path("."), cipher)
        requests = Queue()
        server = PeerServer(0, [route])
        conn = server.conn = FakeAS2(threaded=False)
        conn.publish = lambda topic, data: requests.put((topic, data))
        self.serve(server)

        def client():
            ws = self.enterContext(connect(self.app.server_port))
            self.assertEqual(ws.recv(timeout=2), "ready")
            return ws

        def send(ws, **fields):
            ticket = os.urandom(16)
            ws.send(wire.seal(cipher, wire.SSH_COMMAND, ticket + json.dumps(fields).encode()))
            return ticket

        def exchange(count):
            commands = [requests.get(timeout=2) for _ in range(count)]
            for topic, text in reversed(commands):
                self.assertEqual(topic, USLAM_COMMAND)
                for reply in service.respond(text):
                    conn.callbacks[USLAM_REPORT]({"data": {"data": reply}})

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
        # The browser can leave while both existing Orin sessions are live.
        conn.is_connected = False
        reconnect = self.enterContext(patch(
            "communication.webrtc.local_peer.connect_local",
            side_effect=lambda peer, ip: setattr(peer, "is_connected", True),
        ))
        ticket = send(first, op="close", session=left, seq=1)
        exchange(1)
        result(first, ticket)
        first.close()
        self.assertEqual(list(service.sessions), [right])
        ticket = send(second, op="close", session=right, seq=1)
        exchange(1)
        result(second, ticket)
        reconnect.assert_called_once_with(conn, conn.ip)
        self.assertFalse(service.sessions)
        self.assertTrue(conn.is_connected)
