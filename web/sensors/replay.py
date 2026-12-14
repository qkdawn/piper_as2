"""Local AS2 recording preview. No DDS participant, publisher or device access."""

from contextlib import ExitStack
from functools import lru_cache
from heapq import merge
from threading import Lock

from .collector import LASER_IMU, preview
from .cloud import cloud_values
from .quality import Metric
from .bag_quality import Timeline
from .bags import DATA, open_recording, recording_paths
from .schema import CLOUD, ROBOT, decode, ros_name

MAX_SCAN = 8 * 1024**2
EAGER_LIMIT = 64 * 1024**2
_lock = Lock()


def _frames(db, part, lazy):
    # Select metadata only for lazy scans. Shards may use different topic IDs.
    return db.execute("""
        SELECT m.timestamp, ?, m.id, t.name, t.type, length(m.data),
               CASE WHEN ? THEN NULL ELSE m.data END
        FROM messages m JOIN topics t ON t.id=m.topic_id
        WHERE t.serialization_format='cdr' AND t.name IN (?,?)
        ORDER BY m.timestamp,m.id
    """, (part, lazy, CLOUD[2:], LASER_IMU[2:]))


def _message(db, row, topic, limit):
    result = db.execute("SELECT data FROM messages WHERE id=? AND length(data)<=?", (row, limit)).fetchone()
    if not result:
        raise ValueError("消息过大或录包已变更")
    return decode(ROBOT[topic], result[0])


def scan_rows(db, limit=-1):
    """Small scan index shared by map selection and thumbnails. Read just the CDR time prefix."""
    return db.execute("""
        SELECT m.timestamp, m.id, length(m.data), substr(m.data,1,12)
        FROM messages m JOIN topics t ON t.id=m.topic_id
        WHERE t.name=? AND t.type=? AND t.serialization_format='cdr' ORDER BY m.timestamp,m.id LIMIT ?
    """, (CLOUD[2:], ros_name(ROBOT[CLOUD]), limit))


def preview_cloud(name):
    """Read only the first scan without evicting a loaded replay."""
    for path in recording_paths(name, DATA):
        with open_recording(path) as db:
            first = scan_rows(db, limit=1).fetchone()
            if first and 0 < first[2] <= MAX_SCAN:
                return cloud_values(_message(db, first[1], CLOUD, MAX_SCAN), 8000).tobytes()
    return b""


def recording(name):
    paths = recording_paths(name, DATA)
    stats = tuple((p.stat().st_size, p.stat().st_mtime_ns) for p in paths)
    with _lock:
        return _timeline(paths, stats, len(paths) > 1 or stats[0][0] > EAGER_LIMIT)


class ScanIndex:
    def __init__(self):
        self.ids = []

    def __len__(self):
        return len(self.ids)

    def __getitem__(self, index):
        path, row = self.ids[index]
        with open_recording(path) as db:
            return preview(CLOUD, _message(db, row, CLOUD, MAX_SCAN))[1]


@lru_cache(maxsize=1)
def _timeline(paths, modified, lazy):
    """One arrival timeline. Only small bags decode every frame for quality diagnostics."""
    streams, scans = {}, ScanIndex() if lazy else []
    timing, metrics = Timeline(), {}
    start, imu_count = None, 0
    with ExitStack() as stack:
        dbs = [stack.enter_context(open_recording(p)) for p in paths]
        if lazy:
            count = sum(db.execute("SELECT count(*) FROM messages").fetchone()[0] for db in dbs)
            stride = max(1, (count + 7999) // 8000)
        frames = merge(*(_frames(db, n, lazy=lazy) for n, db in enumerate(dbs)))
        for index, (stamp, part, row, name, kind, size, raw) in enumerate(frames):
            topic = "rt" + name
            if not lazy and index >= 20000:
                raise ValueError("网页预览最多支持 20,000 条雷达消息")
            if kind != ros_name(ROBOT[topic]):
                if lazy:
                    continue
                raise ValueError("录包话题类型不匹配")
            if start is None:
                start = stamp
            ms = (stamp - start) / 1e6
            if lazy and topic == CLOUD:
                if size > MAX_SCAN or len(scans) >= 50000:
                    raise ValueError("超出点云预览上限")
                scans.ids.append((paths[part], row))
                sample = {}
            elif lazy:
                imu_count += 1
                if (imu_count-1) % stride:
                    continue
                sample, _ = preview(topic, _message(dbs[part], row, topic, 65536))
            else:
                message = decode(ROBOT[topic], raw)
                timing.add(name, stamp, message)
                sample, points = preview(topic, message)
                if topic == CLOUD:
                    scans.append(points)
                if topic not in metrics:
                    metrics[topic] = Metric()
                metrics[topic].add(size, stamp / 1e9)
                metrics[topic].sample(topic, sample)
            stream = streams.setdefault(topic, dict(topic=topic, type=kind, events=[]))
            stream["events"].append([ms, size, sample])
    if not streams:
        raise ValueError("录包中没有可预览的雷达点云或 IMU")
    for topic, metric in metrics.items():
        stats = metric.report(stamp / 1e9, live=False)
        streams[topic].update({k: stats[k] for k in (
            "frame", "mean_hz", "mean_mbps", "mean_interval_ms", "p95_ms", "p99_ms",
            "max_gap_ms", "backwards", "duplicates", "gaps_over_2500ms", "errors",
        )})
    details = dict(indexed=True, imuCount=imu_count) if lazy else dict(quality=timing.report())
    return dict(name=paths[0].parent.name, start=start/1e6, duration=ms,
                streams=list(streams.values()), **details), scans
