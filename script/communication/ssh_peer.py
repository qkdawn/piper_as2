"""Own the local SDK connection shared by SSH, SCP and SFTP."""
import asyncio
from contextlib import asynccontextmanager

from communication.http.local_http import LocalServer
from communication.webrtc.ssh_relay import PORT, Relay, route
from script.deployment.wireless import local_connection


class PeerServer(LocalServer):
    @asynccontextmanager
    async def lifespan(self, app):
        async with super().lifespan(app):
            self.relay = Relay(self.conn)
            self.cleanup.callback(self.relay.unsubscribe)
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
            if self.relay.users:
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
        server.conn = conn
        server.serve("AS2 SSH")
