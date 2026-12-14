"""Read-only WebRTC adapter. Runs only in the existing WebRTC environment."""

import base64
import json
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path

os.environ["NO_PROXY"] = "*"
logging.disable(logging.CRITICAL)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from as2_config import local_device
from unitree_webrtc_sdk import RobotConnection, ChannelSubscriber
from unitree_webrtc_sdk.media.video import VideoStream

TOPICS = {"rt/lf/sportmodestate", "rt/lf/lowstate", "rt/lf/bmsstate", "rt/lf/mainboardstate"}
VIDEO = "webrtc/video"
updates = queue.SimpleQueue()
out = queue.Queue(maxsize=200)


def requests():
    for line in sys.stdin:
        updates.put(set(json.loads(line)) & (TOPICS | {VIDEO}))
    updates.put(None)


def send(t, m):
    try:
        out.put_nowait((t, m))
    except queue.Full:
        pass


def main():
    ip, key = local_device()
    if not key or ip != sys.argv[1]:
        raise RuntimeError("No key for target")
    threading.Thread(target=requests, daemon=True).start()
    with RobotConnection(ip=ip, robot="As2", method="LocalSTA", aes_key=key, request_timeout=4) as conn:
        handles = {}
        video = VideoStream(conn)
        enabled = False
        pair_info = {"remote": ip}
        try:
            ice = conn.raw.pc.sctp.transport.transport._connection
            pair = next(iter(ice._nominated.values()))
            pair_info.update(local=pair.local_candidate.host, remote=pair.remote_candidate.host)
        except (AttributeError, StopIteration):
            pass
        print(json.dumps(["connected", pair_info]), flush=True)
        last = 0
        while conn.is_connected:
            while not updates.empty():
                wanted = updates.get()
                if wanted is None:
                    return
                for t in set(handles) - wanted:
                    handles.pop(t).Close()
                for t in (wanted & TOPICS) - set(handles):
                    handles[t] = ChannelSubscriber(t, connection=conn)
                    handles[t].Init(lambda msg, name=t: send(name, msg))
                if (VIDEO in wanted) != enabled:
                    enabled = VIDEO in wanted
                    video.Start() if enabled else video.Stop()
            if enabled and time.monotonic() - last >= 0.125:
                frame = video.ReadFrame(timeout=0)
                if frame:
                    import cv2

                    last = time.monotonic()
                    ok, b = cv2.imencode(
                        ".jpg", frame.to_ndarray(format="bgr24"), [cv2.IMWRITE_JPEG_QUALITY, 75]
                    )
                    if ok:
                        send(
                            VIDEO,
                            dict(
                                width=frame.width,
                                height=frame.height,
                                pts=frame.pts,
                                time_base=str(frame.time_base),
                                jpeg=base64.b64encode(b).decode(),
                            ),
                        )
            try:
                t, m = out.get(timeout=0.01)
                print(json.dumps([t, m], separators=(",", ":"), allow_nan=False), flush=True)
            except (queue.Empty, ValueError):
                continue


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps(["error", type(e).__name__]), flush=True)
        sys.exit(1)
