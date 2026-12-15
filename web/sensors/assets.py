"""Local data library. Only catalog IDs can be used to act on a resource."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import csv
from io import TextIOWrapper
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
from threading import RLock, Event
import time
from uuid import uuid4
from zipfile import ZipFile

import walk
from as2_slam import PCD, open_map
from .bags import bag_info, bag_files, manifest, open_recording, transfer_receipt
from resource_store import (
    directories,
    child,
    roots,
    database,
    dump,
    labels,
    configure,
    sim_db,
    save_job,
    job_list,
    SIM_MODES,
    store_frames,
)
from .map_jobs import FILES, map_files, plan_reason
from .local_map import cloud_file, read_cloud, encode_cloud
from .cloud import point_fields
from .replay import index_for, indexed_messages, recording, CLOUD, LASER_IMU
from .record import RESERVE
from .comparison import compare_run


def stamp():
    return datetime.now(timezone.utc).strftime("as2-%Y%m%dT%H%M%S-%fZ")


def safe_file(path, limit=4 * 1024**2):
    if path.is_symlink() or path.stat().st_size > limit:
        raise ValueError("文件过大或路径无效")
    return path.read_bytes()


def size(path):
    return sum(
        p.stat().st_size for p in path.iterdir() if p.is_file() and not p.is_symlink()
    )


def bag_details(folder):
    doc, paths = manifest(folder)
    info = bag_info(folder, (doc, paths))
    custom = doc.get("custom_data")
    origin = custom.get("as2_origin") if isinstance(custom, dict) else None
    remote, _ = transfer_receipt(folder, paths)
    if remote and origin == "sim":
        info.update(origin="unknown", originNote="机载同步清单与录包来源冲突")
    elif remote:
        info.update(origin="real", originNote="机载同步 · " + remote)
    elif origin in ("real", "sim"):
        way = {"wired": "有线 DDS", "wifi": "无线 DDS", "bridge": "DDS 桥接"}
        note = way.get(str(custom.get("as2_source"))) if origin == "real" else None
        info.update(origin=origin, originNote=note or "录包元数据 · as2_origin")
    else:
        info.update(origin="unknown", originNote="录包未注明来源")
    rows = doc.get("topics_with_message_count")
    if rows and all(isinstance(row, dict) and isinstance(row.get("topic_metadata"), dict)
                    and type(row.get("message_count")) is int for row in rows):
        def count(topic, msg_type):
            return sum(r["message_count"] for r in rows
                       if r["topic_metadata"].get("name") == topic[2:]
                       and r["topic_metadata"].get("type") == msg_type
                       and r["topic_metadata"].get("serialization_format") == "cdr")

        clouds = count(CLOUD, "sensor_msgs/msg/PointCloud2")
        info["hasLidar"] = bool(clouds or count(LASER_IMU, "sensor_msgs/msg/Imu"))
        if clouds < 3:
            info["mappingReason"] = "离线建图至少需要 3 帧 MID-360 点云"
    return info


def map_origin(info, resources):
    source = info.get("source")
    if info["mode"] == "onboard":
        return "real", "机载录制建图"
    if info["mode"] == "offline" and isinstance(source, str):
        bag = resources.get(source)
        if bag and bag[1]["type"] == "bag":
            return bag[1]["origin"], "来源录包 · " + bag[1]["originNote"]
        if info.get("origin") in ("real", "sim"):
            return info["origin"], "建图时保存的录包来源"
    return "unknown", "缺少可追溯的采集来源"


def catalog(maps):
    names = labels()
    result = {}

    def add(folder, kind, title, meta):
        key = "walk" if kind == "map" and meta.get("readonly") else folder.name
        alias, deleted = names.get(key, (None, 0))
        item = dict(meta, id=key, type=kind, name=alias or title, size=size(folder), deleted=deleted)
        result[key] = folder, item

    for kind, tag, label in (("recordings", "bag", "录制数据"), ("simulations", "sim", "仿真记录")):
        for folder in directories(kind):
            try:
                if tag == "bag":
                    info = bag_details(folder)
                else:
                    with sim_db(folder) as db:
                        info = json.loads(db.execute("SELECT doc FROM info").fetchone()[0])
                    if not info["frames"]:
                        continue
                    info.update(origin="sim", originNote="仿真帧存档")
                    if info["mode"] == "grid":
                        info["scene"] = "现场栅格 · " + (info.get("mapId") or "未标明")[:8]
                    else:
                        info["scene"] = "物理实验场" if info["mode"] == "mujoco" else "室内实验场"
                    info["format"] = "完整录制" if info["full"] else "标准录制"
                when = datetime.fromtimestamp(info["created"] / 1000)
                add(folder, tag, f"{label} {when:%Y-%m-%d %H:%M:%S}", info)
            except (ValueError, OSError, sqlite3.Error, KeyError, TypeError, OverflowError, AttributeError):
                continue

    for p, m in maps.entries(names, deleted=True):
        try:
            grid = m.get("hasGrid", True)
            g = {}
            if grid:
                g = (json.loads(safe_file(p / "grid.json")) if (p / "grid.json").is_file()
                     else walk.read_map(p, preview=True))
            res = g.get("resolution")
            cloud = cloud_file(p)
            if not grid and not cloud:
                continue
            ext = cloud.suffix[1:].lower() if cloud else None
            reason = m.get("planIssue") or plan_reason(g)
            origin, note = map_origin(m, result)
            when = (
                int(datetime.fromisoformat(m["created"]).timestamp() * 1000)
                if m.get("created")
                else None
            )
            add(
                p,
                "map",
                m["name"],
                dict(
                    mode=m["mode"],
                    created=when,
                    resolution=res,
                    dimensions=f"{g['width'] * res:g} × {g['height'] * res:g} m" if grid else "—",
                    source=m.get("source"),
                    origin=origin, originNote=note, plannable=not reason, planReason=reason,
                    format=walk.grid_sources(p)[1].suffix[1:].upper()+" / YAML" if grid else ext.upper(),
                    hasGrid=grid, cloudFormat=ext, hasCloud=bool(cloud),
                    readonly=m["id"] == "walk",
                ),
            )
        except (OSError, KeyError, ValueError, TypeError):
            continue
    # Bridge maps are standalone content-addressed files, outside managed directories.
    for path in maps.folder.glob("*.pcd"):
        key = path.stem
        try:
            if not PCD.fullmatch(key) or path.is_symlink() or not path.is_file():
                continue
            info = path.stat()
            result[key] = path, dict(
                id=key, type="map", mode="pcd", name="机载点云 " + key[4:12],
                created=int(info.st_mtime * 1000), size=info.st_size,
                format="PCD", hasGrid=False, hasCloud=True, cloudFormat="pcd",
                origin="real", originNote="机载建图同步", plannable=False, planReason=plan_reason(None),
                readonly=True, deleted=0,
            )
        except OSError:
            continue
    return result


def import_map(stage, title):
    cloud = cloud_file(stage)
    if cloud:
        read_cloud(cloud)
    grid = any(p.suffix.lower() in (".yaml", ".yml", ".pgm", ".png") for p in stage.iterdir())
    if not grid and not cloud:
        raise ValueError("缺少地图图片或点云")
    key = uuid4().hex
    info = dict(id=key, name=title, created=datetime.now(timezone.utc).isoformat(),
                mode="import", phase="saved", hasGrid=grid, hasCloud=bool(cloud))
    if grid:
        if sum(p.suffix.lower() in (".pgm", ".png") for p in stage.iterdir()) != 1:
            raise ValueError("请为每份地图选择一张原图")
        data = walk.read_map(stage, preview=True)
        data.pop("pixels")
        info["resolution"] = data["resolution"]
        (stage / "grid.json").write_bytes(dump(data))
    (stage / "info.json").write_bytes(dump(info))
    return "maps", key


def validate_bag(stage):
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
    return "recordings", stamp()


def valid_name(name):
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 100
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
        or name.strip() in (".", "..")
    ):
        raise ValueError("请输入有效的名称，最多 100 个字符")
    return name.strip()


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


@contextmanager
def csv_file(z, name, header):
    with z.open(name, "w", force_zip64=True) as out, TextIOWrapper(out, encoding="utf8", newline="") as text:
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(header)
        yield writer


def export_files(z, folder, item, prefix, fmt, check):
    import zlib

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
        return
    if item["type"] == "bag" and fmt != "raw":
        key = item["id"]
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
        return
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


class Library:
    def __init__(self, maps):
        self.maps = maps
        self.lock = RLock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.active = {}
        self.uploads = set()
        for j in job_list():
            if j["phase"] in ("等待", "处理中"):
                j.update(phase="已中断", finished_at=datetime.now(timezone.utc).isoformat())
                save_job(j)

    def listing(self, compare=None):
        if compare:
            return compare_run(compare)
        items = [r for _, r in catalog(self.maps).values()]
        root = roots()[0]
        used = sum(x["size"] for x in items)
        free = shutil.disk_usage(root).free
        storage = dict(
            path=str(root),
            free=free,
            used=used,
            cache=sum(size(d / "indexes") for d in roots() if (d / "indexes").is_dir()),
        )
        return dict(items=items, storage=storage)

    def recordings(self, *, simulation=False):
        items = catalog(self.maps).values()
        bags = [dict(name=r["id"], title=r["name"], count=r["count"], seconds=r["seconds"],
                     origin=r["origin"], mappingReason=r.get("mappingReason"))
                for _, r in items if r["type"] == "bag" and not r["deleted"]]
        bags.sort(key=lambda row: row["name"], reverse=True)
        if simulation:
            runs = [dict(name=r["id"], title=r["name"], count=r["frames"], seconds=r["seconds"],
                         origin="sim", laser=True, created=r["created"])
                    for _, r in items if r["type"] == "sim" and not r["deleted"] and r["finished"]
                    and r["mode"] in ("manual", "auto", "mixed") and r["frames"] >= 3]
            return sorted(runs, key=lambda row: row["created"], reverse=True) + bags
        return bags

    def download(self, key):
        if re.fullmatch("[a-f0-9]{32}", key) and key not in self.active:
            for root in roots():
                file = root / "exports" / (key + ".zip")
                if file.is_file() and file.resolve() == file:
                    return file
        raise ValueError("资源不可用")

    def staging(self, key):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("上传编号无效")
        return child(roots()[0] / "incoming", key)

    def close(self):
        with self.lock:
            for event, _ in self.active.values():
                event.set()
        self.pool.shutdown()

    def upload(self, key, name, length, src):
        with self.lock:
            path = self.staging(key)
            target = path / part_name(name)
            if self.locked(key) or key in self.uploads:
                raise ValueError("正在处理此上传")
            path.mkdir(parents=True, exist_ok=True)
            if length + RESERVE > shutil.disk_usage(path).free:
                raise ValueError("存储空间不足")
            self.uploads.add(key)
        try:
            handle = target.open("xb")
            try:
                with handle:
                    while length:
                        chunk = src.read(min(length, 1024 * 1024))
                        if not chunk:
                            raise ValueError("上传中断")
                        handle.write(chunk)
                        length -= len(chunk)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return dict(ok=True)
        finally:
            with self.lock:
                self.uploads.remove(key)

    def import_resource(self, base, data, check):
        stage = self.staging(data["upload"])
        for file in stage.glob("*.zip"):
            with ZipFile(file) as z:
                if (
                    len(z.infolist()) > 10000
                    or sum(f.file_size for f in z.infolist()) + RESERVE
                    > shutil.disk_usage(base).free
                ):
                    raise ValueError("压缩包过大")
                for f in z.infolist():
                    if f.is_dir():
                        continue
                    name = part_name(Path(f.filename).name)
                    with z.open(f) as src, (stage / name).open("xb") as dst:
                        stream(src, dst, check)
            file.unlink()
        title = valid_name(data["name"])
        names = {x.name for x in stage.iterdir()}
        if "metadata.yaml" in names and all(
            x in ("metadata.yaml", "transfer.json") or x.endswith(".db3") for x in names
        ):
            kind, uid = validate_bag(stage)
            if "transfer.json" in names and not transfer_receipt(stage)[0]:
                raise ValueError("机载同步清单与录包不匹配")
        elif names == {"simulation.json", "frames.jsonl"}:
            kind, uid = import_sim(stage, check)
        elif all(x in FILES or Path(x).suffix.lower() in
                 (".pgm", ".png", ".yaml", ".yml", ".ply", ".pcd") for x in names):
            kind, uid = import_map(stage, title)
        else:
            raise ValueError("请导入完整录包、地图或仿真记录")
        check(0)
        taken = {r["name"] for _, r in catalog(self.maps).values()}
        label = title
        if label in taken:
            if not data.get("keep"):
                raise ValueError("已跳过同名资源")
            i = 2
            while label in taken:
                label = f"{title} ({i})"
                i += 1
        dest = base / kind
        dest.mkdir(exist_ok=True)
        with database() as db:
            db.execute("INSERT INTO labels(id,name) VALUES(?,?)", (uid, label))
            stage.rename(dest / uid)

    def export_resource(self, target, entries, fmt, check):
        target.parent.mkdir(exist_ok=True)
        with ZipFile(target, "x", allowZip64=True) as z:
            for i, (folder, item) in enumerate(entries, 1):
                name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", item["name"])
                prefix = f"{i}-{name}/" if len(entries) > 1 else ""
                export_files(z, folder, item, prefix, fmt, check)

    def process(self, j, event, data, entries):
        key = j["id"]
        base = roots()[0]
        target = base / "exports" / f"{key}.part"
        done = 0
        last = 0

        def check(n):
            nonlocal done, last
            if event.is_set():
                raise InterruptedError()
            done += n
            if time.monotonic() - last > 0.4:
                if shutil.disk_usage(base).free < RESERVE:
                    raise ValueError("磁盘剩余空间不足")
                last = time.monotonic()
                j["progress"] = min(99, int(100 * done / max(1, j["size"])))
                save_job(j)

        try:
            j.update(phase="处理中", started_at=datetime.now(timezone.utc).isoformat())
            check(0)
            if data["op"] == "export":
                self.export_resource(target, entries, data.get("format", "raw"), check)
                check(0)
                target.replace(target.with_suffix(".zip"))
                j["download"] = "/resources/download?id=" + key
            else:
                self.import_resource(base, data, check)
            j.update(phase="已完成", progress=100)
        except InterruptedError:
            j.update(phase="已取消")
        except Exception as exc:
            j.update(
                phase="失败",
                error=str(exc)[:110]
                if isinstance(exc, ValueError)
                else "格式有误或存储空间不足",
            )
        finally:
            j["finished_at"] = datetime.now(timezone.utc).isoformat()
            try:
                save_job(j)
                if data["op"] == "import":
                    shutil.rmtree(self.staging(data["upload"]), ignore_errors=True)
                else:
                    target.unlink(missing_ok=True)
            finally:
                with self.lock:
                    self.active.pop(key, None)

    def locked(self, key):
        return any(key in resources for _, resources in self.active.values())

    def submit(self, data, ids, entries):
        if data["op"] == "import":
            path = self.staging(data["upload"])
            if not path.is_dir() or self.locked(data["upload"]) or data["upload"] in self.uploads:
                raise ValueError("未找到上传文件")
            amount = size(path)
            title = "导入 · " + valid_name(data["name"])
            resources = [data["upload"]]
        else:
            if data.get("format", "raw") not in ("raw", "grid", "ply", "pcd", "imu", "quality",
                                                 "track", "params", "stats", "metadata"):
                raise ValueError("导出格式无效")
            amount = sum(item["size"] for _, item in entries)
            title = "导出 · " + (entries[0][1]["name"] if len(entries) == 1 else f"{len(entries)} 项")
            resources = ids
        key, event = uuid4().hex, Event()
        job = dict(id=key, title=title, phase="等待", progress=0, size=amount,
                   created_at=datetime.now(timezone.utc).isoformat())
        save_job(job)
        self.active[key] = (event, resources)
        self.pool.submit(self.process, job, event, data, entries)
        return job

    def action(self, data):
        with self.lock:
            op = data["op"]
            if op == "cancel":
                if data["id"] in self.active:
                    self.active[data["id"]][0].set()
                return {}
            if op == "configure":
                if (
                    self.active or self.uploads
                    or self.maps.center.recorder.detail["recording"]
                    or self.maps.status()["phase"] in ("running", "stopping", "ready")
                ):
                    raise ValueError("当前有任务正在使用存储目录")
                configure(data["path"])
                return {}
            if op == "clear":
                if self.active:
                    raise ValueError("请等待任务完成")
                for base in roots():
                    for pattern in ("indexes/*.idx", "exports/*.zip"):
                        for p in base.glob(pattern):
                            if (
                                p.resolve().parent == base / p.parent.name
                                and re.fullmatch("[a-f0-9]{32}|[a-f0-9]{65}", p.stem)
                            ):
                                p.unlink()
                for job in job_list():
                    if job.pop("download", None):
                        job.update(phase="缓存已清理")
                        save_job(job)
                return {}
            ids = data.get("ids", [])
            if (
                not isinstance(ids, list)
                or len(ids) != len(set(ids))
                or (not ids and op != "import")
            ):
                raise ValueError("请选择资源")
            items = catalog(self.maps)
            if any(k not in items for k in ids):
                raise ValueError("资源不存在")
            entries = [items[k] for k in ids]
            if op in ("export", "import"):
                return self.submit(data, ids, entries)
            if op not in ("rename", "restore", "trash", "purge"):
                raise ValueError("未知操作")
            remove = {}
            job = self.maps.status()
            for folder, r in entries:
                if r.get("readonly") or bool(r["deleted"]) != (
                    op in ("purge", "restore")
                ):
                    raise ValueError("只读资源或资源状态已改变")
                if self.locked(r["id"]) or (
                    job["phase"] in ("running", "stopping", "ready")
                    and job.get("source") == r["id"]
                ):
                    raise ValueError("资源正在使用")
                if (
                    r["type"] == "sim"
                    and not r.get("finished")
                    and time.time() - (folder / "frames.db").stat().st_mtime < 30
                ):
                    raise ValueError("仿真录制仍在进行")
                if op == "purge":
                    if r["type"] == "bag":
                        allowed = {"metadata.yaml", "transfer.json", *(f.name for f in bag_files(folder))}
                    elif r["type"] == "map":
                        allowed = set(map_files(folder))
                    else:
                        allowed = {"frames.db"}
                    remove[folder] = list(folder.iterdir())
                    if data.get("confirm") != ids or any(
                        p.name not in allowed or not p.is_file() or p.is_symlink()
                        for p in remove[folder]
                    ):
                        raise ValueError("永久删除需要确认且资源目录不能包含其他文件")
            with database() as db:
                for folder, r in entries:
                    key = r["id"]
                    if op == "purge":
                        for file in remove[folder]:
                            file.unlink()
                        folder.rmdir()
                        db.execute("DELETE FROM labels WHERE id=?", (key,))
                    elif op == "rename":
                        db.execute(
                            "INSERT OR REPLACE INTO labels(id,name) VALUES(?,?)",
                            (key, valid_name(data["name"])),
                        )
                    else:
                        db.execute("INSERT OR IGNORE INTO labels(id) VALUES(?)", (key,))
                        db.execute(
                            "UPDATE labels SET deleted=? WHERE id=?",
                            (int(time.time() * 1000) if op == "trash" else 0, key),
                        )
            return {}
