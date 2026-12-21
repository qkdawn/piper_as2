"""OpenSSH ProxyCommand for one paired AS2. stdout is SSH binary data only."""
import base64
import os
from contextlib import suppress
from pathlib import Path
from queue import Empty, Queue
import sys
from threading import Thread

ROOT = Path(__file__).resolve().parents[2]


def pump(link, output):
    queue = Queue(maxsize=8)

    def reader():
        while True:
            try:
                block = os.read(0, 5888)
            except OSError:
                block = b""
            queue.put(block)
            if not block:
                return

    Thread(target=reader, daemon=True).start()
    turn = 0
    while True:
        try:
            data = queue.get_nowait()
            if not data:
                return
        except Empty:
            data = b""
        turn += 1
        _, reply = link.window("exchange", turn=turn, block=base64.b64encode(data).decode())
        if reply == b"\1":
            return
        if not reply.startswith(b"\0"):
            raise ConnectionError("Invalid SSH response")
        if len(reply) > 1:
            output.write(reply[1:])
            output.flush()


def main():
    if os.name == "nt":
        import msvcrt
        for fd in (0, 1):
            msvcrt.setmode(fd, os.O_BINARY)
    output = os.fdopen(os.dup(1), "wb")
    # Keep SDK console messages out of the SSH stream.
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
    sys.path.insert(0, str(ROOT))
    from script.data import storage_wire as wire
    from script.deployment.wireless import local_connection

    cipher = wire.load_key(Path.home() / ".config/as2/ssh.key")
    with output, local_connection() as conn:
        from data.library.storage_link import Wireless, USLAM_REPORT

        link = Wireless(conn, cipher, wire.SSH_COMMAND, wire.SSH_REPLY)
        unsubscribe = conn.subscribe(USLAM_REPORT, link.receive)
        try:
            link.open()
            pump(link, output)
        finally:
            try:
                if link.session and conn.is_connected:
                    with suppress(ConnectionError, TimeoutError, ValueError):
                        link.window("close")
            finally:
                unsubscribe()


if __name__ == "__main__":
    main()
