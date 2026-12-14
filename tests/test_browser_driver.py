import asyncio
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from browser_driver import BrowserConnection
    from as2_webrtc import AsyncSportClient, SportClient
    from unitree_webrtc_sdk.core.channel import ChannelSubscriber
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional Unitree SDK not installed")


class BrowserDriverTests(unittest.TestCase):
    def setUp(self):
        self.conn = BrowserConnection("127.0.0.1")
        self.addCleanup(self.conn.close)

    def test_subscription(self):
        sub = ChannelSubscriber("rt/lowstate", connection=self.conn)
        sub.Init()
        self.assertEqual(self.conn.exchange([]), [{"type": "subscribe", "topic": "rt/lf/lowstate"}])
        self.conn.exchange([{"type": "msg", "topic": sub.topic, "data": {"tick": 9}}])
        self.assertEqual(sub.Read(timeout=0).tick, 9)
        sub.Close()
        self.assertEqual(self.conn.exchange([]), [{"type": "unsubscribe", "topic": sub.topic}])
        self.assertIsNone(self.conn.raw)

    def test_binary_reply_preserves_timestamp_and_payload(self):
        from browser_rtc import InputError, packet_data
        import struct
        header = b'{"type":"res","data":{}}'
        wire = struct.pack("<QHxx", 123456, len(header)) + header + bytes(range(256))
        with self.assertRaises(InputError):
            packet_data(wire[:20], self.conn.datachannel)
        packet = packet_data(wire, self.conn.datachannel)
        self.assertEqual(packet["time"], 123456)
        self.assertEqual(packet["frames"][0]["data"]["data"], bytes(range(256)))

    def test_relay_rejects_stale_feedback(self):
        from browser_rtc import InputError, relay
        ws = AsyncMock()
        ws.receive.return_value = {"type": "websocket.receive", "text": '{"time":0}'}
        with self.assertRaises(InputError):
            asyncio.run(relay(ws, self.conn, None))

    def test_motion_does_not_backlog(self):
        sport = SportClient(self.conn)
        sport.Init()
        sport.Move(.1, 0, 0)
        sport.Move(.2, 0, 0)
        frame, = self.conn.exchange([])
        self.assertEqual(json.loads(frame["data"]["parameter"])["x"], .2)
        with patch("browser_driver.monotonic", side_effect=[1, 1.2]):
            sport.Move(.1, 0, 0)
            self.assertEqual(self.conn.exchange([]), [])

    def test_stale_mapping_request_is_never_replayed(self):
        with patch("browser_driver.monotonic", side_effect=[1, 3]):
            self.conn.publish("rt/uslam/client_command", "as2map/start")
            with self.assertRaises(ConnectionError):
                self.conn.exchange([])
        self.assertFalse(self.conn.is_connected)

    def test_stop_supersedes_move_and_disconnect_fails_pending_rpc(self):
        sport = AsyncSportClient(self.conn)
        sport.Init()

        async def stop():
            sport.Move(.1, 0, 0)
            return await sport.StopMove()

        for disconnect in (False, True):
            result = asyncio.run_coroutine_threadsafe(stop(), self.conn.loop)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline and not self.conn.datachannel.pub_sub.future_resolver.pending_callbacks:
                time.sleep(.002)
            request, = self.conn.exchange([])
            identity = request["data"]["header"]["identity"]
            self.assertEqual(identity["api_id"], 1003)
            if disconnect:
                self.conn.close()
                self.assertFalse(self.conn.is_connected)
                self.assertNotEqual(result.result(timeout=.5), 0)
            else:
                header = {"identity": identity, "status": {"code": 0}}
                self.conn.exchange([{"type": "res", "topic": "rt/api/sport/response",
                                     "data": {"header": header, "data": ""}}])
                self.assertEqual(result.result(timeout=.5), 0)
