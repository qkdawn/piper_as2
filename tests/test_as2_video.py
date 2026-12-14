"""Exercise the SDK video listener locally, without a robot or camera."""

import asyncio
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
try:
    import av
    import cv2
    import numpy as np
    from as2_video import CameraUnavailable, PreviewBudget, VideoPreview
except ModuleNotFoundError as exc:
    if exc.name not in {"av", "cv2", "numpy", "unitree_webrtc_sdk", "unitree_webrtc_connect"}:
        raise
    raise unittest.SkipTest("Optional WebRTC packages not installed")


class PreviewBudgetTest(unittest.TestCase):
    @patch("as2_video.monotonic")
    def test_feedback_gap_and_gradual_recovery(self, now):
        budget = PreviewBudget()
        now.return_value = 10
        self.assertEqual(budget.fps(False), 15)
        budget.sport_frame(10)
        self.assertEqual(budget.fps(True), 10)
        now.return_value = 10.4
        self.assertEqual(budget.fps(False), 5)
        now.return_value = 11.3
        self.assertEqual(budget.fps(True), 5)
        budget.sport_frame(11.3)
        self.assertEqual(budget.fps(False), 5)
        for index in range(1, 72):
            now.return_value = 11.3 + index / 10
            budget.sport_frame(now.return_value)
            if index == 10:
                self.assertEqual(budget.fps(False), 5)
        self.assertEqual(budget.fps(False), 15)
        self.assertEqual(budget.stats(False)["max_sport_gap_ms"], 1300)

    @patch("as2_video.monotonic")
    def test_repeated_interruptions_never_stop_preview_or_double_count(self, now):
        budget = PreviewBudget()
        budget.sport_frame(10)
        for number in range(1, 5):
            now.return_value = 10 + number
            for _ in range(2):
                stats = budget.stats(True)
                self.assertEqual(stats["sport_interruptions"], number)
                self.assertEqual(stats["last_interruption_ms"], 1000)
                self.assertNotIn("video_resume_ms", stats)
                self.assertEqual(stats["video_fps_limit"], 5)
            budget.sport_frame(now.return_value)
            stats = budget.stats(False)
            self.assertEqual(stats["sport_interruptions"], number)
            self.assertEqual(stats["video_fps_limit"], 5)
        for i in range(1, 612):
            budget.sport_frame(14 + i / 10)
        now.return_value = 76.1
        budget.sport_frame(now.return_value)
        self.assertEqual(budget.stats(False)["video_fps_limit"], 5)

    @patch("as2_video.monotonic")
    def test_weak_link_recovery_and_transport_samples(self, now):
        budget = PreviewBudget()
        channel = Mock()
        sctp = channel.transport
        sctp._sack_misordered = {11, 12, 13}
        pair = Mock(local_addr=("192.168.1.10", 2000), remote_addr=("169.254.1.2", 1000))
        sctp.transport.transport._connection._nominated = {1: pair}
        budget.sport_frame(10)
        budget.observe_channel(channel, 10.25)
        now.return_value = 10.25
        self.assertEqual(budget.fps(False), 5)
        budget.sport_frame(11)
        self.assertFalse(budget.stats(False)["reduced"])
        sctp._sack_misordered.clear()
        budget.observe_channel(channel, 11.01)
        data = budget.stats(False)
        self.assertEqual(data["ice_route"], "192.168.1.10 → 169.254.1.2")
        self.assertEqual(data["sctp_pending"], 0)
        self.assertEqual(data["interruption_sctp_peak"], 3)
        budget.sport_frame(12)
        for i in range(1, 912):
            now.return_value = 12 + i / 10
            budget.sport_frame(now.return_value)
            if i == 151:
                self.assertTrue(budget.stats(False)["reduced"])
                self.assertEqual(budget.stats(False)["interruptions_60s"], 2)
                self.assertEqual(budget.fps(False), 10)
            if i == 300:
                self.assertEqual(budget.fps(False), 10)
                self.assertEqual(budget.fps(True), 5)
        self.assertFalse(budget.stats(False)["reduced"])
        self.assertEqual(budget.stats(False)["interruptions_60s"], 0)
        self.assertEqual(budget.fps(False), 15)

    @patch("as2_video.monotonic")
    def test_loop_lag_reduces_preview_and_probe_stops(self, now):
        now.return_value = 20
        loop = Mock(spec=asyncio.AbstractEventLoop)
        budget, closed = PreviewBudget(), Event()
        budget.watch_loop(loop, closed)
        callback, due = loop.call_soon_threadsafe.call_args.args
        now.return_value = 20.1
        callback(due)
        self.assertEqual(budget.stats(False)["loop_lag_ms"], 100)
        self.assertEqual(budget.fps(False), 5)
        closed.set()
        callback(20.2)
        self.assertEqual(loop.call_later.call_count, 1)


class VideoPreviewTest(unittest.TestCase):
    def setUp(self):
        self.conn = Mock(is_connected=True)
        self.preview = VideoPreview(self.conn)
        self.addCleanup(self.preview.close)
        self.stopped = Event()
        self.conn.set_media_channel.side_effect = self.switch

    def switch(self, kind, on):
        if on:
            callback = self.conn.add_frame_listener.call_args.args[1]
            callback(av.VideoFrame.from_ndarray(np.full((90, 160, 3), 100, np.uint8), format="bgr24"))
        else:
            self.stopped.set()

    def test_on_demand_shared_video_and_idle_stop(self):
        self.preview.idle_seconds = 0.5
        self.conn.set_media_channel.assert_not_called()
        jpeg = self.preview.frame()
        self.assertEqual(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).shape, (90, 160, 3))
        self.assertEqual(self.preview.frame(), jpeg)
        self.conn.set_media_channel.assert_called_once_with("video", True)
        self.assertTrue(self.stopped.wait(2))
        self.assertEqual(self.conn.set_media_channel.call_args_list,
                         [call("video", True), call("video", False)])
        self.conn.add_frame_listener.return_value.assert_called_once_with()
        self.conn.close.assert_not_called()

    def test_stale_frame_refused_and_close_stops_video(self):
        jpeg = self.preview.frame()
        with self.preview._ready:
            self.preview._latest = (self.preview._latest[0] - 1, jpeg)
        self.preview.wait_seconds = 0.02
        with self.assertRaisesRegex(CameraUnavailable, "未收到视频帧"):
            self.preview.frame()
        self.preview.close()
        self.assertTrue(self.stopped.is_set())
        with self.assertRaisesRegex(CameraUnavailable, "已断开"):
            self.preview.frame()
        self.conn.close.assert_not_called()

    def test_feedback_loss_keeps_the_same_track_and_delivers_new_frames(self):
        def switch(kind, on):
            if on:
                callback = self.conn.add_frame_listener.call_args.args[1]
                callback(av.VideoFrame.from_ndarray(np.zeros((720, 1280, 3), np.uint8), format="bgr24"))
            else:
                self.stopped.set()

        self.conn.set_media_channel.side_effect = switch
        self.preview.moving = lambda: True
        jpeg = self.preview.frame()
        self.assertEqual(cv2.imdecode(np.frombuffer(jpeg, np.uint8), 1).shape, (540, 960, 3))
        self.preview.budget.sport_frame(0)
        self.assertFalse(self.stopped.wait(0.25))
        with self.preview._ready:
            self.preview._latest = None
        switch("video", True)
        degraded = self.preview.frame()
        self.assertEqual(cv2.imdecode(np.frombuffer(degraded, np.uint8), 1).shape, (360, 640, 3))
        self.conn.set_media_channel.assert_called_once_with("video", True)
        self.conn.close.assert_not_called()
