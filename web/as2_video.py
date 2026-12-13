"""On-demand dashboard preview over an existing AS2 WebRTC connection."""

import asyncio
import logging
from collections import deque
from threading import Condition, Thread
from time import monotonic, perf_counter

from unitree_webrtc_sdk.media import VideoStream

from as2_camera import CameraUnavailable


class PreviewBudget:
    """Advisory timing only. The SDK loop never waits for the video worker."""

    slow_gap = 0.3
    stable_seconds = 90

    def __init__(self, pause_gap=0.65):
        self.pause_gap = pause_gap
        self.last_sport = None
        self.gap_ms = self.lag_ms = self.jpeg_ms = None
        self.max_gap_ms = self.max_lag_ms = 0
        self.slow_until = 0
        self.interruptions = 0
        self.last_gap_ms = self.last_recovery = None
        self.recent_gaps = deque(maxlen=100)
        self.reduced_until = 0.0
        self.reorder_depth = self.max_reorder_depth = None
        self.pending_since_frame = self.pending_last_gap = None
        self.ice_route = None

    def watch_loop(self, loop, closed, sample=None):
        if not isinstance(loop, asyncio.AbstractEventLoop):
            return

        def tick(due):
            if closed.is_set():
                return
            now = monotonic()
            self.lag_ms = max(0, round((now - due) * 1000))
            self.max_lag_ms = max(self.max_lag_ms, self.lag_ms)
            if self.lag_ms >= 80:
                self.slow_until = max(self.slow_until, now + 2)
            if sample is not None:
                try:
                    sample(now)
                except Exception:
                    logging.exception("AS2 link sampling failed")
            # Only one pending callback, even after a long stall.
            loop.call_later(0.1, tick, now + 0.1)

        loop.call_soon_threadsafe(tick, monotonic())

    def observe_channel(self, channel, now):
        # Read optional aiortc counters only on its own loop. These are
        # out-of-order chunks, not packet loss or retransmission counts.
        sctp = getattr(channel, "transport", None)
        pending = getattr(sctp, "_sack_misordered", None)
        if isinstance(pending, set):
            self.reorder_depth = len(pending)
            self.max_reorder_depth = max(self.max_reorder_depth or 0, len(pending))
            self.pending_since_frame = max(self.pending_since_frame or 0, len(pending))
            if pending:
                self.slow_until = max(self.slow_until, now + 2)
        ice = getattr(getattr(sctp, "transport", None), "transport", None)
        pairs = getattr(getattr(ice, "_connection", None), "_nominated", None)
        pair = pairs.get(1) if isinstance(pairs, dict) else None
        local, remote = getattr(pair, "local_addr", None), getattr(pair, "remote_addr", None)
        self.ice_route = f"{local[0]} → {remote[0]}" if local and remote else None

    def sport_frame(self, now):
        if self.last_sport is not None:
            gap = now - self.last_sport
            self.gap_ms = round(gap * 1000)
            self.max_gap_ms = max(self.max_gap_ms, self.gap_ms)
            if gap > self.pause_gap:
                self.interruptions += 1
                self.recent_gaps.append(now)
                self.last_gap_ms = self.gap_ms
                self.pending_last_gap = self.pending_since_frame
                # Reduce local processing without toggling the WebRTC video track.
                recent = self.last_recovery is not None and now - self.last_recovery < 60
                if recent or now < self.reduced_until:
                    self.reduced_until = now + self.stable_seconds
                self.last_recovery = now
            if gap >= self.slow_gap:
                self.slow_until = max(self.slow_until, now + 2)
        self.last_sport = now
        self.pending_since_frame = None

    def fps(self, moving):
        now = monotonic()
        age = now - self.last_sport if self.last_sport is not None else 0
        if age >= self.slow_gap or now < self.slow_until:
            return 5
        if now < self.reduced_until:
            return 5 if moving else 10
        return 10 if moving else 15

    def stats(self, moving):
        now = monotonic()
        age = now - self.last_sport if self.last_sport is not None else 0
        interrupted = age > self.pause_gap
        return dict(video_fps_limit=self.fps(moving), sport_gap_ms=self.gap_ms,
                    sport_interruptions=self.interruptions + int(interrupted),
                    interruptions_60s=sum(t > now - 60 for t in self.recent_gaps) + int(interrupted),
                    reduced=now < self.reduced_until,
                    ice_route=self.ice_route, sctp_pending=self.reorder_depth,
                    max_sctp_pending=self.max_reorder_depth,
                    interruption_sctp_peak=self.pending_since_frame if interrupted else self.pending_last_gap,
                    last_interruption_ms=round(age * 1000) if interrupted else self.last_gap_ms,
                    loop_lag_ms=self.lag_ms, jpeg_ms=self.jpeg_ms,
                    max_sport_gap_ms=self.max_gap_ms, max_loop_lag_ms=self.max_lag_ms)


class VideoPreview:
    """Share one video track and one latest JPEG between local preview tabs."""

    idle_seconds = 1.2
    wait_seconds = 3.0
    max_age = 0.35
    profiles = {15: (1280, 85), 10: (960, 75), 5: (640, 65)}

    def __init__(self, conn, budget=None, moving=lambda: False):
        self.conn = conn
        self.budget = budget or PreviewBudget()
        self.moving = moving
        self._ready = Condition()
        self._worker = None
        self._closed = False
        self._until = 0
        self._latest = None

    def _check_available(self):
        if self._closed or not self.conn.is_connected:
            raise CameraUnavailable("真机已断开")

    def frame(self):
        with self._ready:
            self._check_available()
            # An outstanding frame request is still a viewer during a video gap.
            self._until = monotonic() + self.wait_seconds + self.idle_seconds
            if self._worker is None:
                self._worker = Thread(target=self._run, name="as2-video", daemon=True)
                self._worker.start()
            # Never send a frozen preview as a current frame.
            self._ready.wait_for(
                lambda: self._closed or self._worker is None or
                (self._latest and monotonic() - self._latest[0] <= self.max_age),
                timeout=self.wait_seconds,
            )
            self._check_available()
            if not self._latest or monotonic() - self._latest[0] > self.max_age:
                raise CameraUnavailable("未收到视频帧，正在重试")
            self._until = monotonic() + self.idle_seconds
            return self._latest[1]

    def _run(self):
        try:
            import cv2

            # Read from the SDK's one-frame queue off the connection event loop.
            stream = VideoStream(connection=self.conn)
            try:
                stream.Start()
                due = 0
                while self.conn.is_connected:
                    with self._ready:
                        if self._closed or monotonic() >= self._until:
                            break
                    frame = stream.ReadFrame(timeout=0.1)
                    fps = self.budget.fps(self.moving())
                    last = monotonic()
                    if frame is None or last < due:
                        continue
                    # Drop surplus frames before pixel conversion and JPEG encoding.
                    due = (last if last - due >= 1 / fps else due) + 1 / fps
                    started = perf_counter()
                    width, quality = self.profiles[fps]
                    if frame.width > width:
                        height = max(1, round(frame.height * width / frame.width))
                        frame = frame.reformat(width=width, height=height, format="bgr24")
                    image = frame.to_ndarray(format="bgr24")
                    ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
                    self.budget.jpeg_ms = round((perf_counter() - started) * 1000, 1)
                    if ok:
                        with self._ready:
                            self._latest = last, jpeg.tobytes()
                            self._ready.notify_all()
            finally:
                stream.Stop()
        except Exception:
            logging.exception("AS2 video preview failed")
        finally:
            with self._ready:
                self.budget.jpeg_ms = None
                self._latest = self._worker = None
                self._ready.notify_all()

    def close(self):
        with self._ready:
            self._closed = True
            worker = self._worker
            self._ready.notify_all()
        if worker:
            worker.join(timeout=1)
