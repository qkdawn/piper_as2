"""Explicit local rosbag2 output for standard CDR topics, bounded size and I/O queue."""

from datetime import datetime, timezone
import queue
import shutil
import threading
import time
from rosbags.rosbag2 import Writer

from .schema import root, ROS, ROBOT, ros_name
from .adapters import RECORDABLE
from .body_record import BODY_TOPICS, body_store
from .bags import DATA, valid_dataset

RESERVE = 1024**3


def capacity(free):
    # Leave space for the OS and for SQLite journaling and indexes.
    return min(1024**3, max(0, (free - RESERVE) // 2))


class Recorder:
    def __init__(self):
        self.worker = None
        self.detail = {"recording": False}
        self.lock = threading.Lock()

    def start(self, topics):
        if not topics or not set(topics) <= RECORDABLE:
            raise ValueError("请选择可录制的 ROS 2 话题")
        if self.worker and self.worker.is_alive():
            raise ValueError("请等上一段录制结束")
        DATA.mkdir(parents=True, exist_ok=True)
        limit = capacity(shutil.disk_usage(DATA).free)
        if limit < 8 * 1024**2:
            raise ValueError("磁盘空间不足，至少保留 1 GiB")
        started = datetime.now(timezone.utc)
        now = started.strftime("as2-%Y%m%dT%H%M%S-%fZ")
        self.jobs = queue.Queue(1024)
        self.pending = 0
        self.topics = set(topics)
        self.started = time.perf_counter()
        self.detail = dict(
            recording=True,
            dataset=now,
            started_at=started.isoformat(),
            topics=sorted(topics),
            bytes=0,
            limit=limit,
            written=0,
            dropped=0,
            error="",
        )
        self.worker = threading.Thread(target=self._write, args=(DATA / now,), daemon=False)
        self.worker.start()

    def push(self, topic, raw, info):
        if not self.detail["recording"] or topic not in self.topics:
            return
        with self.lock:
            if self.detail["recording"]:
                try:
                    if self.pending + len(raw) > 64 * 1024**2:
                        raise queue.Full
                    self.jobs.put_nowait((topic, info if isinstance(info, int) else time.time_ns(), raw))
                    self.pending += len(raw)
                except queue.Full:
                    self.detail["dropped"] += 1

    def stop(self):
        with self.lock:
            self.detail["recording"] = False
        if self.worker:
            self.worker.join(timeout=8)

    def _write(self, path):
        try:
            with Writer(path, version=8) as writer:
                channels = {}
                while self.detail["recording"] or not self.jobs.empty():
                    try:
                        t, stamp, raw = self.jobs.get(timeout=0.2)
                        with self.lock:
                            self.pending -= len(raw)
                    except queue.Empty:
                        continue
                    if self.detail["bytes"] + len(raw) > self.detail["limit"] or (
                        self.detail["written"] % 20 == 0
                        and shutil.disk_usage(DATA).free < RESERVE + len(raw)
                    ):
                        self.detail["error"] = "达到录制空间上限"
                        self.detail["dropped"] += 1 + self.jobs.qsize()
                        break
                    if t not in channels:
                        store = body_store() if t in BODY_TOPICS else ROS
                        channels[t] = writer.add_connection(t[2:], ros_name(ROBOT[t]), typestore=store)
                    writer.write(channels[t], stamp, raw)
                    self.detail["written"] += 1
                    self.detail["bytes"] += len(raw)
        except Exception as exc:
            self.detail["error"] = type(exc).__name__
        finally:
            self.detail["recording"] = False
            self.detail["finished_at"] = datetime.now(timezone.utc).isoformat()
            self.detail["seconds"] = round(time.perf_counter() - self.started, 2)

    def status(self):
        result = dict(
            self.detail,
            datasets=sorted(
                [p.name for p in DATA.glob("*") if valid_dataset(p.name) and (p / "metadata.yaml").is_file()], reverse=True
            )[:20],
        )
        if result["recording"]:
            result["seconds"] = round(time.perf_counter() - self.started, 1)
        result["free"] = shutil.disk_usage(DATA if DATA.exists() else root).free
        if "dataset" in result:
            result["disk_bytes"] = sum(
                p.stat().st_size for p in (DATA / result["dataset"]).glob("*") if p.is_file()
            )
        return result
