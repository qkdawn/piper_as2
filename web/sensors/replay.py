"""Local AS2 recording preview. No DDS participant, publisher or device access."""

from functools import lru_cache
from threading import Lock

from .collector import LASER_IMU, preview
from .cloud import cloud_values
from .quality import Metric
from .bag_quality import Timeline
from .bags import DATA, open_recording, recording_path, messages
from .schema import CLOUD, ROBOT, decode, ros_name

_lock = Lock()


def preview_cloud(name):
    """Read only the first scan without evicting a loaded replay or creating files."""
    path = recording_path(name, DATA)
    with open_recording(path) as db:
        row = db.execute("""
            SELECT messages.id, length(messages.data)
            FROM messages JOIN topics ON messages.topic_id = topics.id
            WHERE topics.name=? AND topics.type=? AND topics.serialization_format='cdr'
            ORDER BY messages.timestamp, messages.id LIMIT 1
        """, (CLOUD[2:], ros_name(ROBOT[CLOUD]))).fetchone()
        if not row or not 0 < row[1] <= 8 * 1024**2:
            return b""
        raw = db.execute("SELECT data FROM messages WHERE id=?", (row[0],)).fetchone()[0]
        return cloud_values(decode(ROBOT[CLOUD], raw), 8000).tobytes()


def recording(name):
    path = recording_path(name, DATA)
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
    with open_recording(path) as db:
        rows = messages(db, (CLOUD[2:], LASER_IMU[2:]))
        cdr = (row for row in rows if row[2] == "cdr")
        for i, (topic, kind, _, stamp, raw) in enumerate(cdr):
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
