"""AS2 recording access over WebRTC. Single consumer, no shell or arbitrary paths."""
import json
import os
from pathlib import Path
import time
import subprocess

if __package__:
    from script.data import as2_storage_remote as agent, storage_wire as wire
else:
    import as2_storage_remote as agent
    import storage_wire as wire


class StorageService:
    def __init__(self, root, cipher):
        self.root, self.cipher = root, cipher
        self.session = None
        self.sequence = 0
        self.metadata = b""
        self.selection = None

    def read(self, query):
        op = query["op"]
        key = query.get("key", "")
        offset = query.get("offset", 0)
        limit = wire.BLOCK * wire.WINDOW
        agent.require(type(offset) is int and 0 <= offset < 2**63, "Bad offset")
        if op == "fetch":
            name = query["name"]
            folder = agent.recording(self.root, key)
            files = agent.snapshot(folder)
            agent.require(self.selection == (key, files) and name in files, "Changed file")
            size = files[name][1]
            agent.require(offset <= size, "Invalid offset")
            with (folder / name).open("rb") as stream:
                stream.seek(offset)
                return size, stream.read(limit)
        if op != "more":
            agent.require(offset == 0, "Invalid offset")
            if op == "manifest":
                folder = agent.recording(self.root, key)
                files = agent.snapshot(folder)
                hashes = agent.worker(self.root, op, key)
                agent.require(files == agent.snapshot(folder), "Changed recording")
                self.selection = key, files
                result = hashes
            elif op in ("overview", "bytes"):
                result = agent.worker(self.root, op, key)
            elif op == "delete_selected" and query.get("confirm") == "permanently-delete-onboard":
                result = agent.worker(self.root, op, key, expected=query["expected"])
            else:
                raise ValueError("Unsupported operation")
            self.metadata = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        return len(self.metadata), self.metadata[offset:offset+limit]

    def respond(self, text):
        if text.startswith('"as2storage/'):
            try:
                text = json.loads(text)
            except ValueError:
                return
        raw = wire.unseal(self.cipher, wire.COMMAND, text)
        if not raw or len(raw) < 18:
            return
        ticket = raw[:16]
        try:
            query = json.loads(raw[16:])
            if query["op"] == "open":
                self.session = os.urandom(16).hex()
                self.sequence, self.metadata, self.selection = 0, b"", None
                data = self.session.encode()
                size = len(data)
            else:
                if (not self.session or query["session"] != self.session
                        or query["seq"] <= self.sequence or time.monotonic() > self.expires):
                    return
                self.sequence = query["seq"]
                size, data = self.read(query)
            self.expires = time.monotonic() + 120
        except (KeyError, ValueError, TypeError, OSError, AttributeError, OverflowError, RuntimeError, subprocess.SubprocessError):
            yield wire.seal(self.cipher, wire.REPLY, wire.HEADER.pack(ticket, 0, 1, 0))
            return
        for pos in range(0, max(1, len(data)), wire.BLOCK):
            header = wire.HEADER.pack(ticket, pos // wire.BLOCK, 0, size)
            yield wire.seal(self.cipher, wire.REPLY, header + data[pos:pos+wire.BLOCK])


def main():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from std_msgs.msg import String

    root = Path.home() / "as2_platform"
    service = StorageService(root, wire.load_key(root / "config/storage.key"))
    rclpy.init()
    node = rclpy.create_node("as2_storage")
    publisher = node.create_publisher(String, "/uslam/server_log", 16)

    def receive(msg):
        text = msg.data
        for reply in service.respond(text):
            publisher.publish(String(data=reply))
            time.sleep(.003)

    node.create_subscription(String, "/uslam/client_command", receive, qos_profile_sensor_data)
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
