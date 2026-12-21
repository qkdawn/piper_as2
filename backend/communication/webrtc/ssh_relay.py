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
    def __init__(self, conn, target=None):
        self.target = target
        self.conn = conn
        self.cipher = wire.load_key(target.folder/"ssh.key" if target else Path.home()/".config/as2/ssh.key")
        self.users = 0
        self.reconnect = asyncio.Lock()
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

    async def ensure_connected(self):
        # Losing the AS2 data channel does not close the Orin's SSH sockets.
        # Reopen one SDK peer for all clients, retaining their session and turn.
        from communication.webrtc.local_peer import connect_local

        async with self.reconnect:
            if not self.conn.is_connected:
                await asyncio.to_thread(self.conn.close)
                await asyncio.to_thread(connect_local, self.conn, self.conn.ip)

    async def stream(self, ws):
        await ws.send_text("ready " + self.target.identity if self.target else "ready")
        while True:
            message = await ws.receive()
            text = message.get("text")
            if not text:
                return
            raw = wire.unseal(self.cipher, wire.SSH_COMMAND, text)
            if not raw or len(raw) < 18:
                return
            # One outstanding request per client. Only forward authenticated SSH
            # frames; the proxy owns retransmission and checks the reply again.
            await self.ensure_connected()
            ticket = raw[:16]
            if ticket in self.pending:
                return
            response = self.pending[ticket] = self.loop.create_future()
            try:
                self.conn.publish(USLAM_COMMAND, text)
                reply = await asyncio.wait_for(response, 1.5)
            except (asyncio.TimeoutError, ConnectionError):
                # The proxy retries with a fresh authenticated sequence number.
                reply = ""
            finally:
                self.pending.pop(ticket, None)
            await ws.send_text(reply)


async def handle(ws):
    relay = ws.app.state.server.relay
    relay.users += 1
    try:
        await ws.accept()
        await relay.stream(ws)
    except (WebSocketDisconnect, OSError):
        pass
    finally:
        relay.users -= 1
        with suppress(RuntimeError, OSError, WebSocketDisconnect):
            await ws.close()


route = WebSocketRoute(PATH, handle)
