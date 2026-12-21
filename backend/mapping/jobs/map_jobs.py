"""One local mapping task. Publish complete maps without replacing their sources."""
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
from mapping.jobs.static_layer import StaticLayer
from mapping.grid.grid import save_grid
from mapping.grid.direction import estimate_rotation, rotation_degrees
from mapping.grid.alignment import rotate_map
from mapping.grid import grid_io
from runtime.config.runtime_config import ROOT, MAPS
from mapping.capture.as2_slam import RECORD
from data.library.file_digest import sha256
from data.library.resource_store import BAG, SIM, database, folders, find, labels, directories
from data.library.bags import manifest, transfer_receipt
from data.quality.bag_quality import recording_timing
from mapping.registration.local_map import (FILES, PCD, catalog_map, cloud_file, encode_cloud, encode_map, map_files,
                        open_map, read_cloud, standalone_clouds)
from mapping.registration.survey import SurveyBuilder, available
from mapping.registration.builder import Builder, bag_scans
from mapping.registration.lio_projection import FastLioBuilder, linked_cloud
from mapping.grid.scan_map import BEAMS, ScanMap, scan_frames
from data.replay.activities import record_mapping
from data.library.asset_metadata import check_revision, source_metadata

def map_name(data):
    name = data.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
        raise ValueError("地图名称需要 1 至 50 个字符")
    return name.strip()


def check_alignment_source(info):
    if (info.get("mode") == "survey" or info.get("origin") == "sim"
            or info.get("simulation") or str(info.get("source", "")).startswith("sim-")):
        raise ValueError("续建和仿真地图需要保留原坐标系")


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


def write_map(folder, info, grid, xyz, poses, registration=None):
    meta = grid.copy()
    pixels = np.asarray(meta.pop("pixels"), dtype=np.uint8).reshape(meta["height"], meta["width"])
    save_grid(folder, pixels, meta["resolution"], meta["origin"])
    digest = grid_io.read_map(folder, max_cells=Builder.size**2, include_pixels=False)["version"]
    info.update(frame="map", version=digest)
    trajectory = json.dumps(poses, allow_nan=False).encode()
    (folder/"poses.json").write_bytes(trajectory)
    if registration is None:
        (folder/"map.ply").write_bytes(encode_map(xyz))
    else:
        cloud = encode_cloud(dict(zip("xyz", xyz.T)), "pcd")
        frame = json.dumps(registration, allow_nan=False).encode()
        (folder/"map.pcd").write_bytes(cloud)
        (folder/"registration.json").write_bytes(frame)
        info.update(cloudSha256=hashlib.sha256(cloud).hexdigest(),
                    trajectorySha256=hashlib.sha256(trajectory).hexdigest(),
                    registrationSha256=hashlib.sha256(frame).hexdigest())
    for filename, obj in (("grid.json", meta), ("info.json", info)):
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
            grid, cloud, reason = catalog_map(path, info, strict=False)
            info.pop("surveyAvailable", None)
            if available(path, info, grid, cloud):
                info["surveyAvailable"] = True
            items.append(dict(info, plannable=not reason, planReason=reason, hasCloud=bool(cloud)))
        for _, stat, alias, item in standalone_clouds(self.folder, names):
            created = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
            items.append(dict(item, created=created.isoformat(), named=bool(alias)))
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
        data.update(self.tracks(json.loads(poses.read_bytes()) if poses.exists() else []))
        return data

    def cloud(self, key):
        with self.lock:
            active = key == self.state.get("id") and self.preview and self.state["phase"] != "saved"
            points = self.cloud_preview if active else None
        if points is None:
            points = read_cloud(cloud_file(self.directory(key)))
        return memoryview(np.ascontiguousarray(points)).cast("B") if points.size else b""

    def static_cloud(self, key):
        with self.lock:
            if key == self.state.get("id") and self.state.get("staticPoints") and self.state["phase"] == "ready":
                return self.builder.static_xyz.tobytes()
        folder = self.directory(key)
        path = folder / "static.xyz"
        if path.is_symlink() or not path.is_file():
            raise ValueError("地图没有静态体素")
        raw = path.read_bytes()
        info = json.loads((folder / "info.json").read_bytes())
        if not raw or len(raw) != info.get("staticPoints", 0)*12 or hashlib.sha256(raw).hexdigest() != info.get("staticSha256"):
            raise ValueError("静态体素校验失败")
        return raw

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
            if (self.state.get("pcd") == pcd and self.state.get("remote") == job
                    and self.state["phase"] != "error"):
                return self.status()
            for _, item in self.entries(labels() if self.managed else {}):
                if (item.get("pcd") == pcd and item.get("remote") == job
                        and item.get("algorithm") == "FAST-LIO2" and item.get("trajectorySha256")):
                    return item
            if (self.state["phase"] in ("running", "stopping", "ready")
                    or self.state.get("stage") == "sync"):
                raise ValueError("本机有未结束的建图任务，请稍后从同次录包建图")
            dataset = linked_recording(job)
            self._start(FastLioBuilder(.1), "offline", dataset, auto=True, name="机载地图 " + job[7:],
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
        algorithm = ("原厂点云 + RTAB-Map" if mode == "survey" else "二维激光射线投票" if simulated
                     else "FAST-LIO2" if isinstance(builder, FastLioBuilder)
                     else "PCL ICP · 局部栅格融合")
        self.state = dict(id=uuid4().hex, mode=mode, source=source, resolution=builder.resolution,
                          algorithm=algorithm, params=params,
                          started_at=datetime.now(timezone.utc).isoformat(),
                          phase="running", frames=0, points=0, message="", **extra)
        self.stop.clear()
        self.thread = threading.Thread(target=self._survey if mode == "survey" else self._run,
                                       daemon=mode!="onboard", name="as2-local-map")
        try:
            self.thread.start()
        except Exception:
            if mode == "survey" or extra.get("stage") == "capture":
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

    def align(self, data):
        key = data.get("id")
        preview = data["op"] == "alignment"
        if preview and self.state.get("phase") == "ready" and key == self.state["id"]:
            check_alignment_source(self.state)
            return dict(degrees=estimate_rotation(self.preview))
        if key == "walk":
            raise ValueError("请选择已入库的导航地图")
        source = self.directory(key)
        info = json.loads((source/"info.json").read_bytes())
        if info.get("id") != key:
            raise ValueError("地图编号不匹配")
        check_alignment_source(info)
        grid = grid_io.read_map(source)
        if preview:
            return dict(degrees=estimate_rotation(grid))
        degrees = rotation_degrees(data.get("degrees"), grid)
        if not degrees:
            raise ValueError("未确定旋转方向，请手动调整角度")
        name = map_name(data)
        folder = folders("maps")[0] if self.managed else self.folder
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp)/"map"
            stage.mkdir()
            for filename in map_files(source):
                shutil.copyfile(source/filename, stage/filename)
            result = rotate_map(stage, degrees)
            result.update(id=uuid4().hex, name=name, named=True, parent=key,
                          scene=info.get("scene", key), revision=info.get("revision", 1)+1,
                          created=datetime.now(timezone.utc).isoformat())
            (stage/"info.json").write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf8")
            stage.rename(folder/result["id"])
        return result

    def action(self, data):
        op = data.get("op")
        if op == "save_capture":
            return self.save_capture(data)
        with self.lock:
            state = self.state
            if op in ("alignment", "align"):
                return self.align(data)
            if op == "survey":
                if state["phase"] in ("running", "stopping", "ready"):
                    raise ValueError("请先结束当前任务并保存或放弃预览")
                folder = self.directory(data.get("id"))
                parent = next((m for m in self.catalog() if m["id"] == folder.name), None)
                if not parent or not parent.get("surveyAvailable"):
                    raise ValueError("请选择带地面参考和点云的真机地图")
                builder = SurveyBuilder(folder, parent, data)
                self.center.reserve_onboard()
                self._start(builder, "survey", parent["id"], **builder.options)
            elif op == "start":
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
                elif self.managed:
                    job, _ = transfer_receipt(find("recordings", source))
                    if job and (key := linked_cloud(self.folder, job)):
                        builder = FastLioBuilder(resolution)
                        extra.update(dataset=source, remote=job, pcd=key, stage="verify")
                if mode == "offline" and not simulated and data.get("staticLayer") is True:
                    extra["staticLayer"] = True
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
                angle = data.get("degrees", 0)
                if angle == "auto" and state.get("onboardRotationDegrees") is not None:
                    angle = 0
                degrees = rotation_degrees(angle, self.preview)
                if degrees:
                    check_alignment_source(state)
                parent = data.get("parent")
                if state["mode"] == "survey":
                    if parent != state["parent"]:
                        raise ValueError("续建结果只能另存为原地图的新版本")
                    self.builder.check_parent()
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
                    if info.get("staticPoints"):
                        raw = self.builder.static_xyz.tobytes()
                        (stage/"static.xyz").write_bytes(raw)
                        info["staticSha256"] = hashlib.sha256(raw).hexdigest()
                    write_map(stage, info, self.preview, self.builder.xyz, self.builder.poses,
                              getattr(self.builder, "registration", None))
                    if state["mode"] == "survey":
                        (stage/"memory.db").write_bytes(self.builder.memory)
                    if degrees:
                        info = rotate_map(stage, degrees)
                    stage.rename(folder/state["id"])
                self.state = info
                self._record("saved")
            else:
                raise ValueError("当前任务不支持此操作")
            return self.status()

    @staticmethod
    def tracks(poses):
        step = max(1, (len(poses)+1199)//1200)
        samples = poses[::step]
        if samples and samples[-1] is not poses[-1]:
            samples.append(poses[-1])
        matrices = [row["map_T_sensor"] for row in samples]
        xy = [[m[0][3], m[1][3]] for m in matrices]
        xyz = [[*p, m[2][3]] for p, m in zip(xy, matrices)] if all(len(m) >= 3 for m in matrices) else []
        return dict(track=xy, track3d=xyz)

    def _publish(self):
        builder = self.builder
        grid = builder.grid()
        tracks = self.tracks(builder.poses)
        with self.lock:
            self.state.pop("preview", None)
            self.state.pop("track", None)
            self.cloud_preview = builder.xyz
            self.preview = dict(grid, version=self.state["id"], **tracks)
            self.state.update(frames=len(builder.poses), points=len(builder.xyz),
                              free=grid["cells"]["free"], occupied=grid["cells"]["occupied"],
                              rmse=builder.error)

    def _survey(self):
        try:
            self.builder.run(self.stop)
            with self.lock:
                if self.stop.is_set():
                    raise ValueError("已放弃本次采集")
                self._publish()
                self.state.update(phase="ready", finished_at=datetime.now(timezone.utc).isoformat(),
                                  **self.builder.stats)
        except Exception as exc:
            if not isinstance(exc, ValueError):
                logging.exception("AS2 survey")
            with self.lock:
                self.state.update(phase="error", finished_at=datetime.now(timezone.utc).isoformat(),
                                  message=str(exc)[:120] if isinstance(exc, ValueError) else "原厂点云续建失败")
                self._record("cancelled" if self.stop.is_set() else "error")
        finally:
            self.center.release_onboard()

    def _run(self):
        problem = ""
        quality = None
        failed = False
        try:
            if self.state["mode"] == "onboard":
                from data.capture.onboard_capture import sync_bag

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
                self.builder.load(self.folder, self.state["pcd"], self.state["remote"])
                if self.builder.onboard_rotation is not None:
                    with self.lock:
                        self.state["onboardRotationDegrees"] = self.builder.onboard_rotation
                if self.builder.pipeline:
                    with self.lock:
                        self.state["params"]["pipeline"] = self.builder.pipeline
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
            native = isinstance(self.builder, FastLioBuilder)
            source = self.state["source"]
            scans = scan_frames(source) if simulated else bag_scans(source, scan_end=native)
            if self.state.get("staticLayer"):
                self.builder.static_layer = StaticLayer()
            published = 0
            for stamp, points, reference, total, original in scans:
                if self.stop.is_set():
                    break
                if self.state.get("auto") and (reference is None or not 7 < np.linalg.norm(reference) < 12):
                    problem = "缺少可靠的初始 IMU 重力方向，请复核录包"
                self.builder.add(stamp, points, reference)
                if native:
                    if not self.builder.poses:
                        continue
                    total = len(self.builder.stamps)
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
        layer = getattr(self.builder, "static_layer", None)
        if layer:
            try:
                complete = not isinstance(self.builder, FastLioBuilder) or (
                    not failed and layer.count == len(self.builder.stamps))
                if complete and not self.stop.is_set() and layer.count >= 3:
                    self._publish()
                    with self.lock:
                        self.state.update(stage="static")
                    xyz = layer.finish(self.stop)
                    if xyz is not None and not self.stop.is_set():
                        with self.lock:
                            self.builder.static_xyz = xyz
                            self.state.update(staticPoints=len(xyz), staticStep=.05)
            except (ValueError, OSError) as exc:
                logging.exception("Static display layer")
                problem = (problem + " 静态体素未生成，原图可用：" + str(exc)).strip()[:160]
            finally:
                layer.close()
                self.builder.static_layer = None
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
            if isinstance(self.builder, FastLioBuilder):
                # Never pair a partial trajectory or interrupted grid with the full native PCD.
                if failed or self.stop.is_set() or self.state["frames"] != self.state.get("total"):
                    usable = False
                    problem = problem or "未完整匹配 FAST-LIO 轨迹，未生成同源地图"
            elif failed and isinstance(self.builder, ScanMap):
                usable = False
            elif isinstance(self.builder, Builder) and usable and (failed or self.state["frames"] != self.state["original"]):
                self.state["partial"] = True
                problem = (f"仅部分预览，已融合 {self.state['frames']}/{self.state['original']} 帧"
                           + ("，" + problem if problem else ""))
            if self.state.get("stage") == "static":
                self.state["stage"] = "done"
            self.state.update(phase="ready" if usable else "error", finished_at=datetime.now(timezone.utc).isoformat(),
                              message=problem or ("" if usable else "连续有效点云不足，未生成地图"))
            if not usable:
                self._record("cancelled" if self.stop.is_set() and not failed else "error")
                return
            if not self.state.get("auto"):
                return
            if self.stop.is_set() or (not native and self.state["frames"] != self.state["original"]):
                problem = problem or "未融合完整录包，仅保留预览"
            reason = problem or grid_io.plan_reason(self.preview)
            if reason:
                self.state.update(planIssue=reason, message=reason + "，未自动保存")
                return
            try:
                self.action(dict(op="save", id=self.state["id"], name=self.state["name"], degrees="auto"))
            except Exception:
                logging.exception("AS2 automatic map save")
                self.state["message"] = "自动保存失败，已保留预览，请手动保存"

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=16)
