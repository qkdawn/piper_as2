"""Nav2 requests over the existing AS2 WebRTC uSLAM channel."""
import json
import uuid
from threading import RLock
from time import monotonic


class NavigationSession:
    def __init__(self, conn):
        self.conn = conn
        self.lock = RLock()
        self.state = {}
        self.received = None
        self.unsubscribe = conn.subscribe("rt/uslam/server_log", self.receive)

    def receive(self, message):
        text = message.get("data")
        if isinstance(text, dict):
            text = text.get("data")
        if not isinstance(text, str) or not text.startswith("AS2NAV "):
            return
        try:
            data = json.loads(text[7:])
        except (ValueError, TypeError):
            return
        if not isinstance(data, dict) or not isinstance(data.get("epoch"), str):
            return
        with self.lock:
            self.state = data
            self.received = monotonic()

    def snapshot(self):
        with self.lock:
            data = dict(self.state)
            age = None if self.received is None else monotonic()-self.received
        data.update(connected=bool(self.conn.is_connected), age=age)
        data["note"] = data.get("error") or (
            "机载导航尚未就绪，请检查导航服务、定位和当前地图" if not data.get("available") else "")
        if not self.conn.is_connected:
            data.update(available=False, phase="offline", note="请先连接 AS2")
        elif not data.get("epoch"):
            data.update(available=False, phase="offline", note="等待机载导航服务响应")
        return data

    def action(self, command):
        if not self.conn.is_connected:
            raise ValueError("请先连接 AS2")
        command = dict(command)
        if command["op"] == "status":
            self.conn.publish("rt/uslam/client_command", "as2nav/"+json.dumps(command))
            return self.snapshot()
        with self.lock:
            epoch = self.state.get("epoch")
        if not epoch:
            raise ValueError("机载导航服务尚未响应")
        command.update(epoch=epoch, id=uuid.uuid4().hex)
        self.conn.publish("rt/uslam/client_command", "as2nav/"+json.dumps(command, allow_nan=False))
        return dict(self.snapshot(), pending=command["id"])

    def close(self):
        self.unsubscribe()
