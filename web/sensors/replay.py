"""Local AS2 recording preview. No DDS participant, publisher or device access."""

from functools import lru_cache
from threading import Lock

from .collector import LASER_IMU, preview
from .cloud import cloud_values
from .quality import Metric
from .bag_quality import Timeline
from .bags import DATA, open_recording, recording_paths, messages
from .schema import CLOUD, ROBOT, decode, ros_name

_lock = Lock()


def preview_cloud(name):
    """Read only the first scan without evicting a loaded replay or creating files."""
    for path in recording_paths(name, DATA):
        points = _first_cloud(path)
        if points:
            return points
    return b""


def _first_cloud(path):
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
    paths = recording_paths(name, DATA)
    stats = tuple((p.stat().st_size, p.stat().st_mtime_ns) for p in paths)
    with _lock:
        if len(paths) > 1 or stats[0][0] > 64 * 1024**2:
            return _indexed(paths, stats)
        return _load(paths[0], stats)


class ScanIndex:
    def __init__(self):
        self.ids = []

    def __len__(self):
        return len(self.ids)

    def __getitem__(self, index):
        path, row_id = self.ids[index]
        with open_recording(path) as db:
            row = db.execute("SELECT data FROM messages WHERE id=? AND length(data)<=8388608",
                             (row_id,)).fetchone()
        if not row:
            raise ValueError("点云帧过大或已变更")
        return preview(CLOUD, decode(ROBOT[CLOUD], row[0]))[1]


@lru_cache(maxsize=1)
def _indexed(paths, modified):
    """Merge each shard's timeline, fetching scan payloads only on demand."""
    from contextlib import ExitStack
    from heapq import merge
    scans = ScanIndex()
    streams = {}
    start = None
    imu_count = 0
    with ExitStack() as stack:
        dbs = [stack.enter_context(open_recording(p)) for p in paths]
        count = sum(db.execute("SELECT count(*) FROM messages").fetchone()[0] for db in dbs)
        stride = max(1, (count + 7999) // 8000)
        cursors = [db.execute("""
            SELECT m.timestamp, ?, m.id, t.name, t.type, length(m.data)
            FROM messages m JOIN topics t ON t.id=m.topic_id
            WHERE t.serialization_format='cdr' AND t.name IN (?,?) ORDER BY m.timestamp,m.id
        """, (n, CLOUD[2:], LASER_IMU[2:])) for n, db in enumerate(dbs)]
        for stamp, part, i, name, kind, size in merge(*cursors):
            topic = "rt"+name
            if kind != ros_name(ROBOT[topic]):
                continue
            db = dbs[part]
            if start is None:
                start = stamp
            ms = (stamp - start)/1e6
            if topic == CLOUD:
                if size > 8388608 or len(scans) >= 50000:
                    raise ValueError("超出点云预览上限")
                scans.ids.append((paths[part], i))
                sample = {}
            else:
                imu_count += 1
                if (imu_count-1) % stride:
                    continue
                if size > 65536:
                    raise ValueError("IMU 消息过大")
                raw = db.execute("SELECT data FROM messages WHERE id=?", (i,)).fetchone()[0]
                sample = preview(topic, decode(ROBOT[topic], raw))[0]
            stream = streams.setdefault(topic, dict(topic=topic, type=ros_name(ROBOT[topic]), events=[]))
            stream["events"].append([ms, size, sample])
    if not streams:
        raise ValueError("录包中没有可预览的雷达点云或 IMU")
    return dict(name=paths[0].parent.name, start=start/1e6, duration=ms, streams=list(streams.values()),
                indexed=True, imuCount=imu_count), scans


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
    return dict(name=path.parent.name, start=start / 1e6, duration=ms, streams=list(streams.values()),
                quality=timing.report()), clouds
