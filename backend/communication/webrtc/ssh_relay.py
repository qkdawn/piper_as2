"""Loopback bridge for paired SSH frames on one local WebRTC connection."""
import asyncio
from contextlib import suppress
from pathlib import Path

from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from communication.webrtc.topics import USLAM_COMMAND, USLAM_REPORT
from script.data import storage_wire as wire

PATH = "/api/ssh/stream"
PORT = 8771


class Relay:
    def __init__(self, conn):
        self.conn = conn
        self.cipher = wire.load_key(Path.home() / ".config/as2/ssh.key")
        self.users = 0
        self.pending = {}
        self.loop = asyncio.get_running_loop()
        self.unsubscribe = conn.subscribe(USLAM_REPORT, self.receive)

    def receive(self, message):
        text = message.get("data")
        if isinstance(text, dict):
            text = text.get("data")
        packet = wire.unseal(self.cipher, wire.SSH_REPLY, text)
        if packet and len(packet) >= wire.HEADER.size:
            self.loop.call_soon_threadsafe(self.deliver, packet[:16], text)

    def deliver(self, ticket, text):
        future = self.pending.get(ticket)
        if future and not future.done():
            future.set_result(text)

    async def stream(self, ws):
        await ws.send_text("ready")
        while self.conn.is_connected:
            message = await ws.receive()
            text = message.get("text")
            if not text or not self.conn.is_connected:
                return
            raw = wire.unseal(self.cipher, wire.SSH_COMMAND, text)
            if not raw or len(raw) < 18 or raw[:16] in self.pending:
                return
            # One outstanding request per client. Only forward authenticated SSH
            # frames; the proxy owns retransmission and checks the reply again.
            ticket = raw[:16]
            response = self.pending[ticket] = self.loop.create_future()
            try:
                self.conn.publish(USLAM_COMMAND, text)
                with suppress(asyncio.TimeoutError):
                    await ws.send_text(await asyncio.wait_for(response, 1.5))
            finally:
                self.pending.pop(ticket, None)


async def handle(ws):
    server = ws.app.state.server
    await ws.accept()
    try:
        session = server.session
        conn = session.conn
        if conn is None:
            diagnostics = getattr(server, "diagnostics", None)
            busy = (getattr(session, "socket_owner", None) is not None
                    or getattr(diagnostics, "socket_owner", None) is not None
                    or getattr(diagnostics, "conn", None) is not None)
            await ws.send_text("busy" if busy else "offline")
            return
        if not conn.is_connected or getattr(conn, "link_mode", "STA-L") not in ("STA-L", "AP"):
            await ws.send_text("busy")
            return
        relay = getattr(conn, "_ssh_relay", None)
        if relay is None:
            relay = conn._ssh_relay = Relay(conn)
        relay.users += 1
        try:
            await relay.stream(ws)
        finally:
            relay.users -= 1
            if not relay.users:
                conn._ssh_relay = None
                relay.unsubscribe()
    except (WebSocketDisconnect, OSError):
        pass
    finally:
        with suppress(RuntimeError, OSError):
            await ws.close()


route = WebSocketRoute(PATH, handle)
