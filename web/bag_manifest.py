"""Read ROS 2 SQLite manifests in recorder order, including legacy local bags."""
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

BAG = r"(?:as2-\d{8}T\d{6}-\d{6}Z|record-[0-9a-f]{12}|rosbag2_[\w.-]+)"


def manifest(folder):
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
