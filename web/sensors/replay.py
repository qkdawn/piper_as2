"""Local AS2 recording preview. No DDS participant, publisher or device access."""

from contextlib import closing
from functools import lru_cache
import re
import sqlite3
from threading import Lock

from .collector import LASER_IMU, preview
from .quality import Metric
from .bag_quality import Timeline
from .record import DATA
from .schema import CLOUD, ROBOT, decode, ros_name

_lock = Lock()


def recording(name):
    if not re.fullmatch(r"as2-\d{8}T\d{6}-\d{6}Z", name):
        raise ValueError("无效的录包名称")
    folder = DATA / name
    path = folder / (name + ".db3")
    if (path.resolve() != DATA.resolve() / name / path.name
            or not path.is_file() or not (folder / "metadata.yaml").is_file()):
        raise ValueError("找不到已完成的本地录包")
    stat = path.stat()
    if stat.st_size > 64 * 1024**2:
        raise ValueError("网页预览支持 64 MiB 以内的录包")
    with _lock:
        return _load(path, stat.st_mtime_ns)


@lru_cache(maxsize=1)
def _load(path, modified):
    streams, clouds = {}, []
    timing = Timeline()
    metrics = {t: Metric() for t in (CLOUD, LASER_IMU)}
    start = None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        query = """SELECT topics.name, topics.type, messages.timestamp, messages.data
                   FROM messages JOIN topics ON messages.topic_id = topics.id
                   WHERE topics.serialization_format='cdr' AND topics.name IN (?, ?)
                   ORDER BY messages.timestamp, messages.id"""
        for i, (topic, kind, stamp, raw) in enumerate(db.execute(query, (CLOUD[2:], LASER_IMU[2:]))):
            if i >= 20000:
                raise ValueError("网页预览最多支持 20,000 条雷达消息")
            t = "rt" + topic
            if kind != ros_name(ROBOT[t]):
                raise ValueError("录包话题类型不匹配")
            if start is None:
                start = stamp
            ms = (stamp - start) / 1e6
            message = decode(ROBOT[t], raw)
            timing.add(topic, stamp, message)
            sample, points = preview(t, message)
            m = metrics[t]
            m.add(len(raw), stamp / 1e9)
            m.sample(t, sample)
            stream = streams.setdefault(t, dict(topic=t, type=kind, events=[]))
            stream["events"].append([ms, len(raw), sample])
            if t == CLOUD:
                clouds.append(points)
    if not streams:
        raise ValueError("录包中没有可预览的雷达点云或 IMU")
    for t, stream in streams.items():
        stats = metrics[t].report(stamp / 1e9, live=False)
        stream.update({k: stats[k] for k in (
            "frame", "mean_hz", "mean_mbps", "mean_interval_ms", "p95_ms", "p99_ms",
            "max_gap_ms", "backwards", "duplicates", "gaps_over_2500ms", "errors",
        )})
    return dict(name=path.stem, start=start / 1e6, duration=ms, streams=list(streams.values()),
                quality=timing.report()), clouds
