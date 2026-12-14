"""Local AS2 recording preview. No DDS participant, publisher or device access."""

from contextlib import closing
from itertools import groupby
import re
import sqlite3
import hashlib
import numpy as np
from uuid import uuid4
from resource_store import BAG, BASE, roots, find, bag_files
from threading import Lock

from .collector import LASER_IMU, preview
from .cloud import cloud_values
from .quality import Metric
from .bag_quality import Timeline
from .record import DATA
from .schema import CLOUD, ROBOT, decode, ros_name

_lock = Lock()


def recording_paths(name):
    if not re.fullmatch(BAG, name):
        raise ValueError("无效的录包名称")
    folder = (
        find("recordings", name) if DATA == BASE / "sensor-recordings" else DATA / name
    )
    return bag_files(folder)


def preview_cloud(name):
    """Read only the first scan without evicting a loaded replay or creating files."""
    for path in recording_paths(name):
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            row = db.execute(
                """
                SELECT messages.id, length(messages.data)
                FROM messages JOIN topics ON messages.topic_id = topics.id
                WHERE topics.name=? AND topics.type=? AND topics.serialization_format='cdr'
                ORDER BY messages.timestamp, messages.id LIMIT 1
            """,
                (CLOUD[2:], ros_name(ROBOT[CLOUD])),
            ).fetchone()
            if not row or not 0 < row[1] <= 8 * 1024**2:
                continue
            raw = db.execute(
                "SELECT data FROM messages WHERE id=?", (row[0],)
            ).fetchone()[0]
            return cloud_values(decode(ROBOT[CLOUD], raw), 8000).tobytes()
    return b""


TOPICS = (CLOUD, LASER_IMU)
ENTRY = np.dtype([("time", "<i8"), ("part", "<i4"), ("id", "<i8")])


def connect(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def signature(paths):
    return tuple((p, p.stat().st_size, p.stat().st_mtime_ns) for p in paths)


def index_for(name):
    paths = recording_paths(name)
    sig = signature(paths)
    folder = roots()[0] / "indexes"
    folder.mkdir(exist_ok=True, parents=True)
    ref = hashlib.sha256(repr(sig).encode()).hexdigest()
    paths_idx = [folder / (ref + str(i) + ".idx") for i in range(2)]
    with _lock:
        if not all(
            f.exists() and f.stat().st_size % ENTRY.itemsize == 0 for f in paths_idx
        ):
            import heapq
            from contextlib import ExitStack

            with ExitStack() as stack:
                cursors = [
                    stack.enter_context(closing(connect(path))) for path in paths
                ]
                for topic, target in zip(TOPICS, paths_idx):
                    tmp = target.with_suffix("." + uuid4().hex)
                    query = """SELECT timestamp,?,id FROM messages WHERE topic_id IN
                        (SELECT id FROM topics WHERE serialization_format='cdr' AND name=? AND type=?)
                        ORDER BY timestamp,id"""
                    try:
                        streams = [
                            db.execute(query, (i, topic[2:], ros_name(ROBOT[topic])))
                            for i, db in enumerate(cursors)
                        ]
                        with tmp.open("xb") as f:
                            import struct

                            pack = struct.Struct("<qiq").pack
                            for t, part, row in heapq.merge(*streams):
                                f.write(pack(t, part, row))
                        tmp.replace(target)
                    finally:
                        tmp.unlink(missing_ok=True)
    tracks = {
        t: np.memmap(p, dtype=ENTRY, mode="r")
        for t, p in zip(TOPICS, paths_idx)
        if p.stat().st_size
    }
    if not tracks:
        raise ValueError("录包中没有可预览的雷达点云或 IMU")
    return paths, tracks


def read_raw(db, row):
    result = db.execute(
        "SELECT data FROM messages WHERE id=? AND length(data)<=?",
        (int(row["id"]), 32 * 1024**2),
    ).fetchone()
    if not result:
        raise ValueError("单帧过大或索引已失效")
    return result[0]


def indexed_messages(paths, topic, rows):
    """Read consecutive runs from one shard at a time, in index order."""
    for part, group in groupby(rows, key=lambda row: int(row["part"])):
        with closing(connect(paths[part])) as db:
            for row in group:
                raw = read_raw(db, row)
                yield int(row["time"]), len(raw), decode(ROBOT[topic], raw)


def cloud_frame(name, number):
    paths, tracks = index_for(name)
    if not 1 <= number <= len(tracks.get(CLOUD, ())):
        raise ValueError("点云帧不存在")
    row = tracks[CLOUD][number - 1]
    with closing(connect(paths[int(row["part"])])) as db:
        msg = decode(ROBOT[CLOUD], read_raw(db, row))
        return cloud_values(msg, max(1, msg.width * msg.height), True)


def recording(name, at=0, include_clouds=True):
    paths, tracks = index_for(name)
    start = min(int(v[0]["time"]) for v in tracks.values())
    end = max(int(v[-1]["time"]) for v in tracks.values())
    duration = (end - start) / 1e6
    at = min(duration, max(0, at))
    # Keep a short overlap for IMU coverage, stepping and interval checks.
    begin = max(0, at - 750) if duration > 6000 else 0
    finish = min(duration, at + 4250) if duration > 6000 else duration
    return _window(tuple(paths), tracks, start, duration, begin, finish, include_clouds)


def _window(paths, tracks, start, duration, begin, finish, include_clouds):
    streams, clouds = [], []
    timing = Timeline()
    prev = nxt = None
    for topic, entries in tracks.items():
        times = entries["time"]
        lo = max(0, int(times.searchsorted(start + round(begin * 1e6))) - 1)
        hi = min(
            len(times),
            int(times.searchsorted(start + round(finish * 1e6), side="right")) + 1,
        )
        if hi - lo > 8192:
            raise ValueError("该时间段消息密度过高")
        if not streams:
            prev = (int(times[lo - 1]) - start) / 1e6 if lo else None
            nxt = (int(times[hi]) - start) / 1e6 if hi < len(times) else None
        events, metric = [], Metric()
        for stamp, size, msg in indexed_messages(paths, topic, entries[lo:hi]):
            timing.add(topic[2:], stamp, msg)
            sample, points = preview(topic, msg)
            metric.add(size, stamp / 1e9)
            metric.sample(topic, sample)
            events.append([(stamp - start) / 1e6, size, sample])
            if topic == CLOUD and include_clouds:
                clouds.append(points)
        stream = dict(
            topic=topic,
            type=ros_name(ROBOT[topic]),
            events=events,
            total=len(times),
            offset=lo,
        )
        stats = metric.report(stamp / 1e9, live=False)
        for k in (
            "frame",
            "mean_hz",
            "mean_mbps",
            "mean_interval_ms",
            "p95_ms",
            "p99_ms",
            "max_gap_ms",
            "backwards",
            "duplicates",
            "gaps_over_2500ms",
            "errors",
        ):
            stream[k] = stats[k]
        streams.append(stream)
    return dict(
        name=paths[0].parent.name,
        start=start / 1e6,
        duration=duration,
        streams=streams,
        quality=timing.report(),
        partial=begin > 0 or finish < duration,
        begin=begin,
        end=finish,
        prev=prev,
        next=nxt,
    ), clouds
