"""Unitree business messages for a browser-validated DataChannel."""

from base64 import b64decode
import json
from time import monotonic
from types import SimpleNamespace

from unitree_webrtc_connect.msgs.pub_sub import WebRTCDataChannelPubSub
from unitree_webrtc_sdk import RobotConnection
from unitree_webrtc_sdk.as2.sport.sport_api import SPORT_API_ID_MOVE, SPORT_API_ID_STOPMOVE
from unitree_webrtc_sdk.core import runtime


class BrowserConnection(RobotConnection):
    def __init__(self, ip):
        super().__init__(ip=ip, method="LocalSTA", robot="As2")
        self.source = self.remote = ""
        self._loop = runtime.background_loop()
        channel = SimpleNamespace(readyState="open", send=self._send)
        self._dc = SimpleNamespace(channel=channel, data_channel_opened=True,
                                   pub_sub=WebRTCDataChannelPubSub(channel))
        self._outbox = []
        self._move = None

    @property
    def datachannel(self):
        return self._dc

    async def _connect(self, loop):
        raise RuntimeError("Only the browser can establish a WebRTC session")

    def _send(self, message):
        frame = json.loads(message)
        if frame["topic"] == "rt/api/sport/request":
            api = frame["data"]["header"]["identity"]["api_id"]
            if api == SPORT_API_ID_MOVE:
                self._move = monotonic(), frame
                return
            if api == SPORT_API_ID_STOPMOVE:
                self._move = None
        if len(self._outbox) >= 128:
            self.close()
            raise ConnectionError("Browser send queue full")
        self._outbox.append((monotonic(), frame))

    def exchange(self, frames):
        """Run SDK callbacks and drain once per browser heartbeat on the SDK loop."""
        if not isinstance(frames, list) or not all(isinstance(f, dict) and "type" in f for f in frames):
            raise ValueError("Invalid browser frames")
        return runtime.call_blocking(self.loop, self._exchange(frames), timeout=0.5)

    async def _exchange(self, frames):
        if not self.is_connected:
            raise ConnectionError("Browser disconnected")
        pub = self._dc.pub_sub
        for frame in frames:
            if "binary" in frame:
                frame["data"]["data"] = b64decode(frame.pop("binary"), validate=True)
            if frame["type"] == "msg":
                callback = pub.subscriptions.get(frame.get("topic"))
                if callback:
                    callback(frame)
            elif frame["type"] == "res":
                pub.run_resolve(frame)
            else:
                self._on_raw_message(frame)
        now = monotonic()
        pending, self._outbox = self._outbox, []
        move, self._move = self._move, None
        if any(now - t > (0.1 if f["type"] == "req" else 1.5) for t, f in pending):
            self.close()
            raise ConnectionError("Browser command expired")
        if move and now - move[0] <= 0.1:
            pending.append(move)
        return [frame for _, frame in pending] if self.is_connected else []

    def close(self):
        self._dc.data_channel_opened = False
        self._dc.channel.readyState = "closed"
        pub = self._dc.pub_sub
        pub.connection_lost_reason = "Browser disconnected"
        runtime.call_soon(self.loop, pub.future_resolver.reject_all_pending,
                          ConnectionError(pub.connection_lost_reason))

    async def close_async(self):
        self.close()
