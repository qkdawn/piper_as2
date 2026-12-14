"""No network or speakers. Pull real aiortc frames from the AS2 audio sender."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    from as2_webrtc.audio.audio_client import AsyncAudioClient, AudioClient
    from unitree_webrtc_sdk.core.runtime import background_loop
    from aiortc import RTCConfiguration, RTCPeerConnection
    from aiortc.mediastreams import MediaStreamError
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name not in {"unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.conn = Mock(loop=asyncio.get_running_loop(), is_connected=True)
        self.conn.request = AsyncMock(side_effect=AssertionError("Unexpected audio RPC"))
        self.new_session()
        self.audio = AsyncAudioClient(self.conn, warmup=0)
        self.audio.Init()
        self.samples = np.arange(960, dtype="<i2").tobytes()

    def new_session(self):
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.addAsyncCleanup(pc.close)
        pc.addTransceiver("audio", direction="sendrecv")
        self.conn.raw = Mock(pc=pc)
        self.conn.add_track = Mock(side_effect=pc.addTrack)

    @property
    def track(self):
        return self.conn.raw.pc.getSenders()[0].track

    async def asyncTearDown(self):
        self.conn.request.assert_not_called()
        self.conn.publish_request_noreply.assert_not_called()

    async def test_continuous_conversion_and_reuse(self):
        for part in (self.samples[:2], self.samples[2:798], self.samples[798:]):
            self.assertEqual(await self.audio.PlayStream("a", "1", part), 0)
        frames = [await self.track.recv() for _ in range(3)]
        self.assertEqual([f.pts for f in frames], [0, 960, 1920])
        for f in frames:
            self.assertEqual((f.sample_rate, f.samples, f.format.name, f.layout.name),
                             (48000, 960, "s16", "stereo"))
        split = np.concatenate([f.to_ndarray().reshape(-1, 2) for f in frames])
        np.testing.assert_array_equal(split[:, 0], split[:, 1])
        self.assertGreater(split[-1, 0], 500)
        self.assertEqual(await self.audio.PlayStream("b", "2", self.samples), 0)
        whole = np.concatenate([(await self.track.recv()).to_ndarray().reshape(-1, 2) for _ in range(3)])
        np.testing.assert_array_equal(split, whole)
        self.conn.add_track.assert_called_once()

    async def test_stop_and_stream_ownership(self):
        other = AsyncAudioClient(self.conn, warmup=0)
        other.Init()
        self.assertEqual(await self.audio.PlayStream("a", "1", self.samples), 0)
        self.assertNotEqual(await other.PlayStream("b", "1", self.samples), 0)
        self.assertNotEqual(await other.PlayStream("a", "2", self.samples), 0)
        self.assertNotEqual(await other.PlayStop("b"), 0)
        self.assertTrue((await self.track.recv()).to_ndarray().any())
        self.assertEqual(await self.audio.PlayStop("a"), 0)
        self.assertFalse((await self.track.recv()).to_ndarray().any())
        self.assertEqual(await other.PlayStream("b", "2", b"\x00\x40"), 0)
        self.assertTrue((await self.track.recv()).to_ndarray().any())
        self.conn.add_track.assert_called_once()

    async def test_warmup_only_once(self):
        audio = AsyncAudioClient(self.conn, warmup=.02)
        audio.Init()
        for name in ["first", "second"]:
            self.assertEqual(await audio.PlayStream("a", name, self.samples[:640]), 0)
            if name == "first":
                self.assertFalse((await self.track.recv()).to_ndarray().any())
            self.assertTrue((await self.track.recv()).to_ndarray().any())

    async def test_disconnect_drops_queue(self):
        await self.audio.PlayStream("a", "1", self.samples)
        old = self.track
        self.conn.is_connected = False
        self.assertEqual(await self.audio.PlayStream("a", "1", self.samples), 3102)
        self.new_session()
        self.conn.is_connected = True
        with self.assertRaises(MediaStreamError):
            await old.recv()
        self.assertIsNone(old.owner)
        self.assertEqual(await self.audio.PlayStream("b", "2", bytes(640)), 0)
        self.assertIsNot(self.track, old)
        self.assertFalse((await self.track.recv()).to_ndarray().any())

    async def test_reject_invalid_or_excessive_input(self):
        client = AsyncAudioClient(self.conn)
        self.assertEqual(await client.PlayStream("a", "1", self.samples), 3103)
        for value in (b"", b"1", "hello", bytes(960002)):
            self.assertNotEqual(await self.audio.PlayStream("a", "1", value), 0)
        self.conn.add_track.assert_not_called()
        self.assertEqual(await self.audio.PlayStream("a", "1", bytes(960000)), 0)
        self.assertNotEqual(await self.audio.PlayStream("a", "1", b"12"), 0)

    async def test_no_outgoing_channel_or_busy_sender(self):
        audio = self.conn.raw.pc.getTransceivers()[0]
        audio.direction = "recvonly"
        self.assertEqual(await self.audio.PlayStream("a", "1", self.samples), 3102)
        audio.direction = "sendrecv"
        audio.sender.replaceTrack(Mock(kind="audio"))
        self.assertEqual(await self.audio.PlayStream("a", "1", self.samples), 100)
        self.conn.add_track.assert_not_called()

    async def test_blocking_and_async_clients_share_one_sender(self):
        self.conn.loop = background_loop()
        client = AudioClient(self.conn, warmup=0)
        client.Init()
        self.assertEqual(client.PlayStream("a", "1", self.samples), 0)
        self.assertEqual(await self.audio.PlayStream("a", "1", self.samples), 0)
        self.assertEqual(client.PlayStop("a"), 0)
        self.conn.add_track.assert_called_once()
