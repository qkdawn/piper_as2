"""Own a single temporary local WebRTC peer when no dashboard is connected."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from communication.http.local_http import LocalServer
from communication.webrtc.ssh_relay import PORT, route
from script.deployment.wireless import local_connection


class PeerServer(LocalServer):
    @asynccontextmanager
    async def lifespan(self, app):
        async with super().lifespan(app):
            loop = asyncio.get_running_loop()
            idle = loop.time()
            task = asyncio.create_task(self.watch(idle))
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def watch(self, idle):
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(1)
            if getattr(self.session.conn, "_ssh_relay", None):
                idle = loop.time()
            elif loop.time() - idle > 3:
                self.runner.should_exit = True
                return


def serve():
    # Bind before creating ICE. Concurrent first clients race only for this
    # loopback port; the winning process owns the peer until the last user exits.
    try:
        server = PeerServer(PORT, [route])
    except OSError:
        return
    with server, local_connection() as conn:
        server.session = SimpleNamespace(conn=conn)
        server.serve("AS2 SSH")
