"""Local bag catalog and read-only SQLite access. No ROS or DDS runtime required."""
from contextlib import closing, contextmanager
from pathlib import Path
import os
import re
import sqlite3


def data_root(repo):
    configured = os.environ.get("AS2_RECORDINGS")
    return Path(configured).resolve() if configured else repo / "sensor-recordings"


DATA = data_root(Path(__file__).resolve().parents[2])


def valid_dataset(name):
    return isinstance(name, str) and re.fullmatch(r"as2-\d{8}T\d{6}-\d{6}Z", name) is not None


def recording_path(name, directory, *, mapping=False):
    if not valid_dataset(name):
        raise ValueError("请选择本地录包" if mapping else "无效的录包名称")
    path = directory / name / (name + ".db3")
    if (path.resolve() != directory.resolve() / name / path.name or not path.is_file()
            or not (path.parent / "metadata.yaml").is_file()):
        raise ValueError("录包不存在或未写完" if mapping else "找不到已完成的本地录包")
    return path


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
    for folder in sorted(root.glob("as2-*"), reverse=True):
        try:
            path = recording_path(folder.name, root)
            meta = path.parent / "metadata.yaml"
            if meta.is_symlink():
                continue
            text = meta.read_text(encoding="utf-8")
            duration = re.search(r"^  duration:\s+nanoseconds: (\d+)", text, re.M)
            count = re.search(r"^  message_count: (\d+)", text, re.M)
            if duration and count:
                recordings.append(dict(name=folder.name, seconds=int(duration[1])/1e9, count=int(count[1])))
        except (OSError, ValueError):
            continue
        if len(recordings) == limit:
            break
    return recordings
