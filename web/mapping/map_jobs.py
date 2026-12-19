"""One local mapping task. Publish complete maps without replacing their sources."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import tempfile
import threading
import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
from mapping.grid import save_grid
from mapping import grid_io
from runtime_config import ROOT, MAPS
from mapping.as2_slam import PCD, RECORD, open_map
from file_digest import sha256
from data.resource_store import BAG, SIM, database, folders, find, labels, directories
from data.bags import manifest, transfer_receipt
from data.bag_quality import recording_timing
from .local_map import encode_map, cloud_file, read_cloud
from .builder import Builder, bag_scans
from .scan_map import BEAMS, ScanMap, scan_frames
from data.activities import record_mapping
from data.asset_metadata import check_revision, source_metadata

FILES = ("map.pgm", "map.yaml", "grid.json", "map.ply", "info.json", "poses.json", "registration.json")


def map_name(data):
    name = data.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
        raise ValueError("地图名称需要 1 至 50 个字符")
    return name.strip()


def plan_reason(grid):
    """Limits of the offline planner, independent of live localization."""
    if not grid:
        return "缺少导航栅格，三维点云不能直接规划路径"
    if grid.get("yaw") or grid.get("mode", "trinary") != "trinary":
        return "路径规划仅支持无旋转的三值栅格"
    if not .025 <= grid["resolution"] <= .10:
        return "路径规划支持 2.5 至 10 cm 分辨率"
    if grid["width"] * grid["height"] > 100000:
        return "超出路径规划的 10 万格上限"
    if not grid["cells"]["free"]:
        return "栅格中没有已观测的空闲区域"
    return ""


def map_reason(folder, info):
    if info.get("planIssue"):
        return info["planIssue"]
    if info.get("hasGrid") is False:
        return plan_reason(None)
    try:
        return plan_reason(grid_io.read_map(folder, preview=True, include_pixels=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "导航栅格不可读"


def linked_recording(job):
    names = labels()
    match = checksums = None
    for folder in directories("recordings"):
        if names.get(folder.name, ("", 0))[1]:
            continue
        remote, files = transfer_receipt(folder)
        if remote == job:
            if match and checksums != files:
                raise ValueError("同一任务有多个内容不同的录包，请手动核对")
            match, checksums = folder.name, files
    if not match:
        raise ValueError("本机缺少同次采集的校验原包，无法仅凭 PCD 生成导航栅格")
    return match


def verify_recording(dataset, job):
    folder = find("recordings", dataset)
    doc, parts = manifest(folder)
    custom = doc.get("custom_data")
    if isinstance(custom, dict) and custom.get("as2_origin") == "sim":
        raise ValueError("录包标记为仿真来源，未关联机载点云")
    remote, files = transfer_receipt(folder, parts)
    if remote != job:
        raise ValueError("关联录包缺少有效的同步清单")
    for name, digest in files.items():
        with (folder / name).open("rb") as stream:
            if sha256(stream) != digest:
                raise ValueError("本地录包与同步清单不符，未生成导航栅格")
    return recording_timing(parts)


def map_files(folder):
    names = [name for name in ("grid.json", "info.json", "poses.json", "registration.json") if (folder/name).is_file()]
    if any(p.suffix.lower() in (".yaml", ".yml") for p in folder.iterdir()):
        names.extend(p.name for p in grid_io.grid_sources(folder))
    cloud = cloud_file(folder)
    if cloud:
        names.append(cloud.name)
    return names


def write_map(folder, info, grid, xyz, poses):
    meta = grid.copy()
    pixels = np.asarray(meta.pop("pixels"), dtype=np.uint8).reshape(meta["height"], meta["width"])
    save_grid(folder, pixels, meta["resolution"], meta["origin"])
    digest = grid_io.read_map(folder, max_cells=Builder.size**2, include_pixels=False)["version"]
    info.update(frame="map", version=digest)
    (folder/"map.ply").write_bytes(encode_map(xyz))
    for filename, obj in (("grid.json", meta), ("info.json", info), ("poses.json", poses)):
        (folder/filename).write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False), encoding="utf8")


class Maps:
    def __init__(self, center, folder=MAPS):
        self.center, self.folder = center, folder
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.state = {"phase":"idle"}
        self.preview = self.cloud_preview = self.builder = None

    @property
    def managed(self):
        return self.folder == ROOT/'sensor-maps'

    def directory(self, key, deleted=False):
        if key == "walk":
            return grid_io.MAP
        if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("地图编号无效")
        path = find("maps",key,deleted) if self.managed else self.folder/key
        return self.checked(path, key)

    @staticmethod
    def checked(path, key):
        if (not path.is_dir() or path.resolve() != path.parent.resolve()/key
                or any((path/name).is_symlink() for name in FILES)):
            raise ValueError("找不到地图")
        return path

    def entries(self, names, deleted=False):
        for path in directories("maps", None if self.managed else [self.folder]):
            alias, removed = names.get(path.name, (None, 0))
            if removed and not deleted:
                continue
            try:
                self.checked(path, path.name)
                info = json.loads((path/"info.json").read_bytes())
                if isinstance(info, dict) and info.get("id") == path.name:
                    info["name"] = alias or info["name"]
                    yield path, info
            except (OSError, ValueError, KeyError):
                continue
        if any(grid_io.MAP.glob("*.y*ml")):
            yield grid_io.MAP, dict(id="walk", name="真实栅格地图", mode="reference")

    def catalog(self, deleted=False):
        names = labels() if self.managed or any(self.folder.glob("pcd-*.pcd")) else {}
        entries = self.entries(names if self.managed else {}, deleted)
        items = []
        for path, info in entries:
            if info.get("pcd") and (alias := names.get(info["id"], (None,))[0]):
                info.update(name=alias, named=True)
            reason = map_reason(path, info)
            try:
                has_cloud = cloud_file(path) is not None
            except (OSError, ValueError):
                has_cloud = False
            items.append(dict(info, plannable=not reason, planReason=reason, hasCloud=has_cloud))
        for path in self.folder.glob("*.pcd"):
            if PCD.fullmatch(path.stem) and not path.is_symlink() and path.is_file():
                created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                alias = names.get(path.stem, (None,))[0]
                items.append(dict(id=path.stem, mode="pcd", created=created.isoformat(), hasGrid=False,
                                  hasCloud=True, plannable=False, planReason=plan_reason(None),
                                  name=alias or "机载点云 " + path.stem[4:12], named=bool(alias)))
        return sorted(items, key=lambda rec:rec.get("created",""), reverse=True)

    def grid(self, key):
        with self.lock:
            if key == self.state.get("id") and self.preview and self.state["phase"] != "saved":
                return self.preview
        folder = self.directory(key)
        if key == "walk":
            return grid_io.reference_grid(folder)
        data = grid_io.read_map(folder, preview=True)
        poses = folder/"poses.json"
        data["track"] = self.track(json.loads(poses.read_bytes())) if poses.exists() and not data["yaw"] else []
        return data

    def cloud(self, key):
        with self.lock:
            active = key == self.state.get("id") and self.preview and self.state["phase"] != "saved"
            points = self.cloud_preview if active else None
        if points is None:
            points = read_cloud(cloud_file(self.directory(key)))
        return memoryview(np.ascontiguousarray(points)).cast("B") if points.size else b""

    def export(self, key, out):
        directory = self.directory(key)
        with ZipFile(out,"w",compression=ZIP_DEFLATED) as z:
            for name in map_files(directory):
                if (directory/name).is_file():
                    z.write(directory/name, name)

    def status(self):
        with self.lock:
            return self.state.copy()

    def derive(self, job, pcd):
        """Dashboard callback after wireless sync. This path cannot start a recorder."""
        if not RECORD.fullmatch(job) or not PCD.fullmatch(pcd):
            raise ValueError("无效的机载采集结果")
        with self.lock:
            if self.state.get("pcd") == pcd and self.state.get("remote") == job:
                return self.status()
            for _, item in self.entries(labels() if self.managed else {}):
                if item.get("pcd") == pcd and item.get("remote") == job:
                    return item
            if (self.state["phase"] in ("running", "stopping", "ready")
                    or self.state.get("stage") == "sync"):
                raise ValueError("本机有未结束的建图任务，请稍后从同次录包建图")
            dataset = linked_recording(job)
            self._start(Builder(.1), "offline", dataset, auto=True, name="机载地图 " + job[7:],
                        stage="verify", pcd=pcd, remote=job, dataset=dataset)
            return self.status()

    def _record(self, phase):
        if self.managed:
            record_mapping(dict(self.state, phase=phase))

    def _start(self, builder, mode, source, **extra):
        self.builder = builder
        self.preview = self.cloud_preview = None
        simulated = isinstance(builder, ScanMap)
        params = dict(resolution=builder.resolution, gridSize=builder.size)
        if simulated:
            params["beams"] = BEAMS
        self.state = dict(id=uuid4().hex, mode=mode, source=source, resolution=builder.resolution,
                          algorithm="二维激光射线投票" if simulated else "PCL ICP · 局部栅格融合", params=params,
                          started_at=datetime.now(timezone.utc).isoformat(),
                          phase="running", frames=0, points=0, message="", **extra)
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, daemon=mode!="onboard", name="as2-local-map")
        try:
            self.thread.start()
        except Exception:
            if extra.get("stage") == "capture":
                self.center.release_onboard()
            self.state = dict(phase="idle")
            self.thread = None
            raise

    def save_capture(self, data):
        # Wireless sync already stored the full PCD. Publish a local name for
        # that immutable file or its verified grid, never copy or rewrite either.
        name = map_name(data)
        key, pcd = data.get("id"), data.get("source")
        if not isinstance(pcd, str) or not PCD.fullmatch(pcd):
            raise ValueError("无效的机载采集结果")
        if key != pcd:
            item = next((m for _, m in self.entries(labels()) if m["id"] == key), None)
            if not item or item.get("pcd") != pcd:
                raise ValueError("采集结果已变化，请刷新")
            if item.get("named") and item["name"] != name:
                raise ValueError("地图已保存，请刷新")
        open_map(self.folder, pcd).close()
        with database() as db:
            db.execute("INSERT OR IGNORE INTO labels(id,name) VALUES(?,?)", (key, name))
            if db.execute("SELECT name,deleted FROM labels WHERE id=?", (key,)).fetchone() != (name, 0):
                raise ValueError("地图已保存或已移除，请刷新")
        with self.lock:
            if self.state.get("id") == key and self.state["phase"] == "saved":
                self.state.update(name=name, named=True)
        return dict(id=key, name=name, named=True)

    def action(self, data):
        op = data.get("op")
        if op == "save_capture":
            return self.save_capture(data)
        with self.lock:
            state = self.state
            if op == "start":
                if state["phase"] in ("running","stopping","ready"):
                    raise ValueError("请先结束当前任务并保存或放弃预览")
                mode, resolution = data.get("mode"), data.get("resolution")
                if mode not in ("offline","onboard"):
                    raise ValueError("请选择建图模式")
                source = data.get("dataset")
                simulated = mode == "offline" and isinstance(source, str) and re.fullmatch(SIM, source)
                builder = ScanMap(resolution) if simulated else Builder(resolution)
                extra = {}
                if mode == "onboard":
                    seconds = data.get("seconds")
                    if type(seconds) is not int or not 5 <= seconds <= 120:
                        raise ValueError("机载录制支持 5 至 120 秒")
                    if data.get("build", True) and data.get("auto"):
                        name = map_name(data)
                    source = "onboard"
                    if data.get("retry"):
                        if (state.get("stage") != "sync" or state["phase"] != "error"
                                or data.get("id") != state.get("id") or not state.get("remote")):
                            raise ValueError("原任务已变化，请刷新")
                        extra = dict(seconds=state["seconds"], stage="sync", remote=state["remote"])
                    else:
                        self.center.reserve_onboard()
                        extra = dict(seconds=seconds, stage="capture")
                    if not data.get("build", True):
                        extra["recordOnly"] = True
                    elif data.get("auto"):
                        extra.update(auto=True, name=name)
                elif simulated:
                    extra.update(origin="sim", dataset=source)
                elif not isinstance(source, str) or not re.fullmatch(BAG,source):
                    raise ValueError("请选择录包")
                self._start(builder, mode, source, **extra)
            elif not state.get("id") or data.get("id") != state["id"]:
                raise ValueError("建图任务已变化，请刷新")
            elif op == "stop" and state["phase"] == "running":
                if state.get("stage") in ("capture", "sync"):
                    raise ValueError("机载任务按时长结束，录包校验完成后可停止融合")
                state["phase"] = "stopping"
                self.stop.set()
            elif op == "discard" and state["phase"] in ("ready","error","saved"):
                if state["phase"] == "ready":
                    self._record("cancelled")
                self.state = dict(phase="idle")
                self.builder = self.preview = self.cloud_preview = None
            elif op == "save" and state["phase"] == "ready":
                name = map_name(data)
                parent = data.get("parent")
                version = {}
                if parent:
                    previous = next((m for m in self.catalog() if m["id"] == parent and parent != "walk"), None)
                    if not previous:
                        raise ValueError("原地图已移除，请重新选择")
                    if self.managed:
                        check_revision(previous, state)
                    version = dict(parent=parent, scene=previous.get("scene", parent),
                                   revision=previous.get("revision", 1) + 1)
                folder=folders("maps")[0] if self.managed else self.folder
                folder.mkdir(parents=True, exist_ok=True)
                info = dict(state, name=name, created=datetime.now(timezone.utc).isoformat(),phase="saved", **version)
                if state.get("pcd") and state["pcd"] == data.get("source"):
                    info["named"] = True
                if state.get("auto"):
                    info["message"] = state.get("planIssue", "")
                if state.get("remote") or state.get("mode") == "onboard":
                    info["origin"] = "real"
                # Publish only a complete set of files. A failed save retains the in-memory preview.
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    stage = Path(tmp)/"map"
                    stage.mkdir()
                    write_map(stage, info, self.preview, self.builder.xyz, self.builder.poses)
                    stage.rename(folder/state["id"])
                self.state = info
                self._record("saved")
            else:
                raise ValueError("当前任务不支持此操作")
            return self.status()

    @staticmethod
    def track(poses):
        step = max(1, len(poses)//1200)
        return [[round(row["map_T_sensor"][i][3], 3) for i in range(2)]
                for row in poses[::step] + ([poses[-1]] if step > 1 else [])]

    def _publish(self):
        builder = self.builder
        grid = builder.grid()
        track = self.track(builder.poses)
        with self.lock:
            self.state.pop("preview", None)
            self.state.pop("track", None)
            self.cloud_preview = builder.xyz
            self.preview = dict(grid, track=track, version=self.state["id"])
            self.state.update(frames=len(builder.poses), points=len(builder.xyz),
                              free=grid["cells"]["free"], occupied=grid["cells"]["occupied"],
                              rmse=builder.error)

    def _run(self):
        problem = ""
        quality = None
        failed = False
        try:
            if self.state["mode"] == "onboard":
                from data.onboard_capture import sync_bag

                def progress(**changes):
                    with self.lock:
                        self.state.update(changes)

                key = self.state.get("remote")
                try:
                    dataset, quality = sync_bag(key, seconds=self.state["seconds"], progress=progress)
                finally:
                    if not key:
                        self.center.release_onboard()
            elif self.state.get("pcd"):
                open_map(self.folder, self.state["pcd"]).close()
                dataset = self.state["dataset"]
                quality = verify_recording(dataset, self.state["remote"])
            if quality is not None:
                with self.lock:
                    self.state.update(stage="verify" if self.state.get("recordOnly") else "build",
                                      source=dataset, dataset=dataset, timing=quality)
                if not {"imu", "cloud"} <= quality.keys():
                    problem = "缺少点云或 IMU 时序校验"
                elif any(s["gaps"] or s["lag_ms"] > 280 for s in quality.values()):
                    problem = "录包存在时间缺口或积压，请在数据中心复核"
            if self.state.get("recordOnly"):
                with self.lock:
                    self.state.pop("preview", None)
                    self.state.pop("track", None)
                    self.state.update(phase="recorded", stage="done", message=problem,
                                      dataset=dataset, source=dataset, finished_at=datetime.now(timezone.utc).isoformat())
                    self.builder = None
                return
            simulated = isinstance(self.builder, ScanMap)
            if self.managed and self.state["mode"] == "offline":
                fields = source_metadata(self.state["source"], simulated)
                with self.lock:
                    self.state.update(fields)
            loader = scan_frames if simulated else bag_scans
            scans = loader(self.state["source"])
            published = 0
            for stamp, points, reference, total, original in scans:
                if self.stop.is_set():
                    break
                if self.state.get("auto") and (reference is None or not 7 < np.linalg.norm(reference) < 12):
                    problem = "缺少可靠的初始 IMU 重力方向，请复核录包"
                self.builder.add(stamp, points, reference)
                with self.lock:
                    self.state.update(total=total, original=original)
                if time.monotonic()-published >= .35:
                    self._publish()
                    published = time.monotonic()
                if len(self.builder.poses) >= 12000:
                    problem = "已达到本次局部建图容量"
                    break
        except ValueError as exc:
            failed = True
            problem = str(exc)[:120]
        except Exception:
            failed = True
            logging.exception("AS2 mapping")
            problem = "点云读取或配准失败"
        try:
            if self.builder.poses:
                self._publish()
        except Exception:
            logging.exception("AS2 map preview")
            with self.lock:
                self.preview = self.cloud_preview = None
                self.state.pop("preview", None)
                self.state.pop("track", None)
                self.state.update(phase="error", frames=0, points=0, message="生成栅格失败",
                                  finished_at=datetime.now(timezone.utc).isoformat())
                self._record("error")
            return
        with self.lock:
            self.state.pop("preview", None)
            self.state.pop("track", None)
            usable = self.state["frames"] >= 3 and (self.state.get("free",0) + self.state.get("occupied",0)) > 0
            # A malformed or mixed-scene laser archive is not a valid map source.
            if failed and isinstance(self.builder, ScanMap):
                usable = False
            self.state.update(phase="ready" if usable else "error", finished_at=datetime.now(timezone.utc).isoformat(),
                              message=problem or ("" if usable else "连续有效点云不足，未生成地图"))
            if not usable:
                self._record("cancelled" if self.stop.is_set() and not failed else "error")
                return
            if not self.state.get("auto"):
                return
            if self.stop.is_set() or self.state["frames"] != self.state["original"]:
                problem = problem or "未融合完整录包，仅保留预览"
            reason = problem or plan_reason(self.preview)
            if reason:
                self.state.update(planIssue=reason, message=reason + "，未自动保存")
                return
            try:
                self.action(dict(op="save", id=self.state["id"], name=self.state["name"]))
            except Exception:
                logging.exception("AS2 automatic map save")
                self.state["message"] = "自动保存失败，已保留预览，请手动保存"

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=16)
