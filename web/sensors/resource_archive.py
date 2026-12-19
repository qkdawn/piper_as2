"""Prepare staged resource imports and write archives. Library owns publication and cleanup."""
from contextlib import closing, contextmanager
import csv
from datetime import datetime, timezone
from io import TextIOWrapper
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4
from zipfile import ZipFile
import zlib

import walk
from as2_slam import PCD, open_map
from resource_store import child, dump, SIM_MODES, sim_db, store_frames
from .bags import bag_info, bag_files, manifest, open_recording, transfer_receipt
from .cloud import point_fields
from .local_map import cloud_file, read_cloud, encode_cloud
from .map_jobs import FILES, map_files
from .record import RESERVE
from .replay import index_for, indexed_messages, recording, CLOUD, LASER_IMU


EXPORT_FORMATS = ("raw", "grid", "ply", "pcd", "imu", "quality", "track", "params", "stats", "metadata")


def safe_file(path, limit=4 * 1024**2):
    if path.is_symlink() or path.stat().st_size > limit:
        raise ValueError("文件过大或路径无效")
    return path.read_bytes()


def part_name(name):
    if (
        Path(name).name != name
        or not re.fullmatch(
            r'[^\\/:*?"<>|\x00-\x1f]+\.(db3|ya?ml|pgm|png|zip|json|ply|pcd|jsonl)', name, re.I
        )
        or Path(name).is_reserved()
    ):
        raise ValueError("不支持的文件名或格式")
    return name


def stream(src, dst, check):
    while True:
        buf = src.read(1024**2)
        if not buf:
            break
        check(len(buf))
        dst.write(buf)


def import_map(stage, title, names):
    cloud = cloud_file(stage)
    if cloud:
        read_cloud(cloud)
    suffixes = [Path(name).suffix.lower() for name in names]
    grid = any(ext in (".yaml", ".yml", ".pgm", ".png") for ext in suffixes)
    if not grid and not cloud:
        raise ValueError("缺少地图图片或点云")
    key = uuid4().hex
    info = dict(id=key, name=title, created=datetime.now(timezone.utc).isoformat(),
                mode="import", phase="saved", hasGrid=grid, hasCloud=bool(cloud))
    if grid:
        if sum(ext in (".pgm", ".png") for ext in suffixes) != 1:
            raise ValueError("请为每份地图选择一张原图")
        data = walk.read_map(stage, preview=True, include_pixels=False)
        info["resolution"] = data["resolution"]
        (stage / "grid.json").write_bytes(dump(data))
    (stage / "info.json").write_bytes(dump(info))
    return "maps", key


def validate_bag(stage, names):
    doc, files = manifest(stage)
    if "relative_file_paths" not in doc:
        raise ValueError("录包缺少分片清单")
    bag_info(stage, (doc, files))
    for f in files:
        with open_recording(f) as db:
            if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise ValueError("录包损坏")
            for table in ("topics", "messages"):
                if db.execute(
                    "SELECT type FROM sqlite_master WHERE name=?", (table,)
                ).fetchone() != ("table",):
                    raise ValueError("录包缺少消息表")
            db.execute(
                "SELECT m.timestamp,m.id,t.name,t.type,t.serialization_format,length(m.data) FROM messages m JOIN topics t ON t.id=m.topic_id LIMIT 1"
            ).fetchone()
    if "transfer.json" in names and not transfer_receipt(stage, files)[0]:
        raise ValueError("机载同步清单与录包不匹配")
    return "recordings", datetime.now(timezone.utc).strftime("as2-%Y%m%dT%H%M%S-%fZ")


def import_sim(stage, check):
    info = json.loads(safe_file(stage / "simulation.json"))
    key = "sim-" + uuid4().hex
    if (
        type(info.get("created")) != int
        or not 0 <= info["created"] < 1e13
        or type(info.get("full")) != bool
    ):
        raise ValueError("仿真信息无效")
    if info["mode"] not in (*SIM_MODES, "mixed"):
        raise ValueError("仿真模式无效")

    def read_frames(stream):
        while line := stream.readline(8 * 1024**2):
            check(len(line))
            yield json.loads(line)

    meta = dict(id=key, finished=True, created=info["created"], full=info["full"], mode=info["mode"])
    with (stage / "frames.jsonl").open("rb") as stream:
        store_frames(stage, meta, read_frames(stream), importing=True)
    (stage / "frames.jsonl").unlink()
    (stage / "simulation.json").unlink()
    return "simulations", key



def prepare_import(stage, base, title, check):
    """Validate the upload before Library publishes the staged directory."""
    for file in stage.glob("*.zip"):
        with ZipFile(file) as z:
            members = z.infolist()
            if len(members) > 10000 or sum(f.file_size for f in members) + RESERVE > shutil.disk_usage(base).free:
                raise ValueError("压缩包过大")
            for f in members:
                if f.is_dir():
                    continue
                name = part_name(Path(f.filename).name)
                with z.open(f) as src, (stage / name).open("xb") as dst:
                    stream(src, dst, check)
        file.unlink()

    names = {x.name for x in stage.iterdir()}
    if "metadata.yaml" in names and all(
        x in ("metadata.yaml", "transfer.json") or x.endswith(".db3") for x in names
    ):
        return validate_bag(stage, names)
    if names == {"simulation.json", "frames.jsonl"}:
        return import_sim(stage, check)
    if all(x in FILES or Path(x).suffix.lower() in
           (".pgm", ".png", ".yaml", ".yml", ".ply", ".pcd") for x in names):
        return import_map(stage, title, names)
    raise ValueError("请导入完整录包、地图或仿真记录")


@contextmanager
def csv_file(z, name, header):
    with z.open(name, "w", force_zip64=True) as out, TextIOWrapper(out, encoding="utf8", newline="") as text:
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(header)
        yield writer


def export_sim(z, folder, item, prefix, fmt, check):
    with sim_db(folder) as db:
        if fmt == "raw":
            z.writestr(
                prefix + "simulation.json",
                db.execute("SELECT doc FROM info").fetchone()[0],
            )
        if fmt in ("params", "stats"):
            keys = (
                ("id", "mode", "full", "scene", "created")
                if fmt == "params"
                else ("seconds", "frames", "size", "mode")
            )
            z.writestr(prefix + fmt + ".json", dump({k: item[k] for k in keys}))
            return
        rows = db.execute("SELECT raw FROM frames ORDER BY n")
        if fmt == "track":
            with csv_file(z, prefix + "trajectory.csv", ("time", "x", "y", "yaw")) as writer:
                for (raw,) in rows:
                    frame = json.loads(zlib.decompress(raw))
                    writer.writerow(map(float, (frame["elapsed"], *frame["truth"])))
                    check(len(raw))
        else:
            with z.open(prefix + "frames.jsonl", "w", force_zip64=True) as f:
                for (raw,) in rows:
                    f.write(zlib.decompress(raw) + b"\n")
                    check(len(raw))


def export_bag_data(z, key, prefix, fmt, check):
    if fmt == "quality":
        with z.open(prefix + "quality.json", "w", force_zip64=True) as f:
            f.write(b"[")
            at = 0
            while True:
                page, _ = recording(key, at, False)
                if at:
                    f.write(b",")
                f.write(dump({k: page[k] for k in ("begin", "end", "quality")}))
                check(0)
                if page["end"] >= page["duration"]:
                    break
                at = page["end"] + 1
            f.write(b"]")
        return
    paths, tracks = index_for(key)
    topic = LASER_IMU if fmt == "imu" else CLOUD
    if topic not in tracks:
        raise ValueError("录包没有对应数据")
    messages = indexed_messages(paths, topic, tracks[topic])
    with closing(messages):
        if fmt == "imu":
            header = ("arrival_ns", "device_ns", "ax", "ay", "az", "wx", "wy", "wz")
            with csv_file(z, prefix + "imu.csv", header) as writer:
                for stamp, size, msg in messages:
                    a, w, t = msg.linear_acceleration, msg.angular_velocity, msg.header.stamp
                    writer.writerow((stamp, t.sec * 10**9 + t.nanosec, a.x, a.y, a.z, w.x, w.y, w.z))
                    check(size)
        else:
            for i, (_, size, msg) in enumerate(messages):
                z.writestr(prefix + f"{i:08d}." + fmt, encode_cloud(point_fields(msg), fmt))
                check(size)


def export_files(z, folder, item, prefix, fmt, check):
    if PCD.fullmatch(item["id"]):
        if fmt not in ("pcd", "raw"):
            raise ValueError("机载点云仅支持 PCD")
        with (
            open_map(folder.parent, item["id"]) as src,
            z.open(prefix + folder.name, "w", force_zip64=True) as out,
        ):
            stream(src, out, check)
        return

    if item["type"] == "sim":
        return export_sim(z, folder, item, prefix, fmt, check)
    if item["type"] == "bag" and fmt != "raw":
        return export_bag_data(z, item["id"], prefix, fmt, check)

    if item["type"] == "bag":
        paths = bag_files(folder)
        files = ["metadata.yaml"] + [p.name for p in paths]
        if transfer_receipt(folder, paths)[0]:
            files.append("transfer.json")
    elif fmt == "grid":
        files = [p.name for p in walk.grid_sources(folder)]
    elif fmt in ("ply", "pcd"):
        cloud = cloud_file(folder)
        if not cloud or cloud.suffix.lower() != "." + fmt:
            raise ValueError("此资源缺少所选点云")
        files = [cloud.name]
    elif fmt == "metadata":
        files = ["grid.json"]
    else:
        files = map_files(folder)
    for name in files:
        path = child(folder, name)
        if not path.is_file():
            if fmt != "raw":
                raise ValueError("此资源缺少所选数据")
            continue
        with (
            path.open("rb") as src,
            z.open(prefix + name, "w", force_zip64=True) as out,
        ):
            stream(src, out, check)


def export_resource(target, entries, fmt, check):
    target.parent.mkdir(exist_ok=True)
    with ZipFile(target, "x", allowZip64=True) as z:
        for i, (folder, item) in enumerate(entries, 1):
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", item["name"])
            prefix = f"{i}-{name}/" if len(entries) > 1 else ""
            export_files(z, folder, item, prefix, fmt, check)
