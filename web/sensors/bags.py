"""Local bag catalog and read-only SQLite access. No ROS or DDS runtime required."""
from contextlib import closing, contextmanager
from pathlib import Path
import os
import re
import sqlite3

from runtime_config import ROOT

BAG = r"(?:as2-\d{8}T\d{6}-\d{6}Z|record-[0-9a-f]{12}|rosbag2_[\w.-]+)"


def manifest(folder):
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError
    meta = folder / "metadata.yaml"
    if folder.is_symlink() or not meta.is_file() or meta.is_symlink() or meta.stat().st_size > 4 * 1024**2:
        raise ValueError("录包元数据路径或大小异常")
    try:
        data = YAML(typ="safe").load(meta.read_bytes()) or {}
        doc = data.get("rosbag2_bagfile_information", data)
        parts = {p.name: p for p in folder.glob("*.db3") if p.is_file() and not p.is_symlink()}
        names = doc.get("relative_file_paths", sorted(parts))
        if (not parts or not isinstance(names, list) or len(names) != len(parts)
                or set(names) != parts.keys() or doc.get("storage_identifier", "sqlite3") != "sqlite3"):
            raise ValueError("录包分片不完整或存储格式不支持")
        return doc, [parts[name] for name in names]
    except (YAMLError, AttributeError, TypeError) as exc:
        raise ValueError("录包元数据无效") from exc


def bag_files(folder):
    return manifest(folder)[1]


def bag_info(folder):
    doc, paths = manifest(folder)
    try:
        return dict(seconds=int(doc["duration"]["nanoseconds"]) / 1e9,
                    count=int(doc["message_count"]), topics=len(doc.get("topics_with_message_count", [])),
                    format="rosbag2", created=int(doc.get("starting_time", {}).get(
                        "nanoseconds_since_epoch", paths[0].stat().st_mtime_ns)) // 1000000)
    except (KeyError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError("录包缺少时间或消息统计") from exc


def data_root(repo):
    configured = os.environ.get("AS2_RECORDINGS")
    return Path(configured).resolve() if configured else repo / "sensor-recordings"


DATA = data_root(ROOT)


def valid_dataset(name):
    return isinstance(name, str) and re.fullmatch(BAG, name) is not None


def recording_paths(name, directory, *, mapping=False):
    if not valid_dataset(name):
        raise ValueError("请选择本地录包" if mapping else "无效的录包名称")
    folder = directory / name
    if folder.resolve() != directory.resolve()/name:
        raise ValueError("录包路径无效")
    return tuple(bag_files(folder))


@contextmanager
def open_recording(path, *, immutable=True):
    mode = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + mode, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        yield db


def messages(db, topics, *, insertion_order=False):
    """Replay in arrival order. Audits use insertion order to detect clock reversals."""
    names = tuple(topics)
    placeholders = ",".join("?" for _ in names)
    order = "m.id" if insertion_order else "m.timestamp, m.id"
    return db.execute(f"""SELECT t.name, t.type, t.serialization_format, m.timestamp, m.data
                          FROM messages m JOIN topics t ON t.id=m.topic_id
                          WHERE t.name IN ({placeholders}) ORDER BY {order}""", names)


def catalog(root, limit):
    recordings = []
    for folder in root.glob("*"):
        if not valid_dataset(folder.name) or folder.resolve() != root.resolve()/folder.name:
            continue
        try:
            info = bag_info(folder)
            recordings.append(dict(name=folder.name, seconds=info["seconds"], count=info["count"], created=info["created"]))
        except (OSError, ValueError):
            continue
    recordings.sort(key=lambda item: (item["created"], item["name"]), reverse=True)
    return recordings[:limit]
