"""One local mapping task. Only an explicit save creates a persistent map."""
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
from walk.grid import save_grid
import walk
from runtime_config import ROOT, MAPS
from as2_slam import PCD
from resource_store import BAG, folders, find, labels, directories
from .local_map import encode_map, cloud_file, read_cloud
from .mapping import Builder, bag_scans
from .collector import LASER_IMU
from .schema import CLOUD

FILES = ("map.pgm", "map.yaml", "grid.json", "map.ply", "info.json", "poses.json")


def map_files(folder):
    names = [name for name in ("grid.json", "info.json", "poses.json") if (folder/name).is_file()]
    if any(p.suffix.lower() in (".yaml", ".yml") for p in folder.iterdir()):
        names.extend(p.name for p in walk.grid_sources(folder))
    cloud = cloud_file(folder)
    if cloud:
        names.append(cloud.name)
    return names


def live_scan(center):
    # Take references under the short collector lock. NumPy work never runs on its thread.
    with center.state_lock:
        state, cloud = center.state, center.cloud
        source = state.get("source")
        if source not in ("bridge", "wifi", "wired") or state.get("body_only"):
            raise ValueError("请先连接含雷达点云的 Zenoh Bridge 或 CycloneDDS")
        if not cloud or cloud[0] != CLOUD or time.perf_counter()-cloud[2] > .85:
            return None
        rows = {r["topic"]:r for r in state["rows"] if r.get("fresh") and r.get("selected")}
        row = rows.get(CLOUD)
        if not row or row.get("stamp_last") is None:
            return None
        imu = rows.get(LASER_IMU, {}).get("sample", {}).get("linear_acceleration")
        gravity = [imu[k] for k in "xyz"] if imu and all(k in imu for k in "xyz") else None
        return (cloud[1], row["stamp_last"], cloud[3], gravity)


def write_map(folder, info, grid, xyz, poses):
    meta = grid.copy()
    pixels = np.asarray(meta.pop("pixels"), dtype=np.uint8).reshape(meta["height"], meta["width"])
    save_grid(folder, pixels, meta["resolution"], meta["origin"])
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
            return walk.MAP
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
        if any(walk.MAP.glob("*.y*ml")):
            yield walk.MAP, dict(id="walk", name="真实栅格地图", mode="reference")

    def catalog(self, deleted=False):
        entries = self.entries(labels() if self.managed else {}, deleted)
        items = [info for _, info in entries]
        for path in self.folder.glob("*.pcd"):
            if PCD.fullmatch(path.stem) and not path.is_symlink() and path.is_file():
                created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                items.append(dict(id=path.stem, mode="pcd", created=created.isoformat(),
                                  name="机载点云 " + path.stem[4:12]))
        return sorted(items, key=lambda rec:rec.get("created",""), reverse=True)

    def grid(self, key):
        with self.lock:
            if key == self.state.get("id") and self.preview and self.state["phase"] != "saved":
                return self.preview
        folder = self.directory(key)
        if key == "walk":
            return walk.page_data(folder)
        data = walk.read_map(folder, preview=True)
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

    def action(self, data):
        op = data.get("op")
        with self.lock:
            state = self.state
            if op == "start":
                if state["phase"] in ("running","stopping","ready"):
                    raise ValueError("请先结束当前任务并保存或放弃预览")
                mode, resolution = data.get("mode"), data.get("resolution")
                if mode not in ("live","offline","onboard"):
                    raise ValueError("请选择建图模式")
                source = data.get("dataset")
                builder = Builder(resolution)
                extra = {}
                if mode == "live":
                    task = self.center.begin_mapping(data.get("source"))
                    self.session = self.center.thread
                    source = self.center.state.get("source") or data.get("source")
                    extra = dict(dataset=task["dataset"], owns_recording=task["recording"])
                elif mode == "onboard":
                    seconds = data.get("seconds")
                    if type(seconds) is not int or not 5 <= seconds <= 120:
                        raise ValueError("机载录制支持 5 至 120 秒")
                    source = "onboard"
                    if data.get("retry"):
                        if (state.get("stage") != "sync" or state["phase"] != "error"
                                or data.get("id") != state.get("id") or not state.get("remote")):
                            raise ValueError("原任务已变化，请刷新")
                        extra = dict(seconds=state["seconds"], stage="sync", remote=state["remote"])
                    else:
                        self.center.reserve_onboard()
                        extra = dict(seconds=seconds, stage="capture")
                elif not isinstance(source, str) or not re.fullmatch(BAG,source):
                    raise ValueError("请选择录包")
                self.builder = builder
                self.preview = self.cloud_preview = None
                self.state = dict(id=uuid4().hex, mode=mode, source=source, resolution=resolution,
                                  started_at=datetime.now(timezone.utc).isoformat(),
                                  phase="running", frames=0, points=0, message="", **extra)
                self.stop.clear()
                self.thread = threading.Thread(target=self._run, daemon=mode!="onboard", name="as2-local-map")
                try:
                    self.thread.start()
                except Exception:
                    if mode == "live":
                        self.center.end_mapping()
                    if mode == "onboard":
                        self.center.release_onboard()
                    self.state = dict(phase="idle")
                    self.thread = None
                    raise
            elif not state.get("id") or data.get("id") != state["id"]:
                raise ValueError("建图任务已变化，请刷新")
            elif op == "stop" and state["phase"] == "running":
                if state.get("stage") in ("capture", "sync"):
                    raise ValueError("机载任务按时长结束，录包校验完成后可停止融合")
                state["phase"] = "stopping"
                self.stop.set()
            elif op == "discard" and state["phase"] in ("ready","error","saved"):
                self.state = dict(phase="idle")
                self.builder = self.preview = self.cloud_preview = None
            elif op == "save" and state["phase"] == "ready":
                name = data.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
                    raise ValueError("地图名称需要 1 至 50 个字符")
                parent = data.get("parent")
                version = {}
                if parent:
                    previous = next((m for m in self.catalog() if m["id"] == parent and parent != "walk"), None)
                    if not previous:
                        raise ValueError("原地图已移除，请重新选择")
                    version = dict(parent=parent, scene=previous.get("scene", parent),
                                   revision=previous.get("revision", 1) + 1)
                folder=folders("maps")[0] if self.managed else self.folder
                folder.mkdir(parents=True, exist_ok=True)
                info = dict(state, name=name.strip(), created=datetime.now(timezone.utc).isoformat(),phase="saved", **version)
                # Publish only a complete set of files. A failed save retains the in-memory preview.
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    stage = Path(tmp)/"map"
                    stage.mkdir()
                    write_map(stage, info, self.preview, self.builder.xyz, self.builder.poses)
                    walk.read_map(stage, max_cells=Builder.size**2)
                    stage.rename(folder/state["id"])
                self.state = info
            else:
                raise ValueError("当前任务不支持此操作")
            return self.status()

    @staticmethod
    def track(poses):
        step = max(1, len(poses)//1200)
        return [[round(row["map_T_sensor"][i][3], 3) for i in range(2)]
                for row in poses[::step] + ([poses[-1]] if step > 1 else [])]

    def _live(self):
        session = self.session
        last, began = None, time.monotonic()
        while not self.stop.is_set():
            if session is not self.center.thread:
                raise ValueError("采集会话已切换")
            if not self.center.recorder.detail["recording"]:
                raise ValueError(self.center.state.get("error") or "录制中断，请检查采集连接和可用空间")
            scan = live_scan(self.center)
            if scan and scan[0] != last:
                last, stamp, points, gravity = scan
                began = time.monotonic()
                yield stamp, points, gravity, None, None
            elif time.monotonic()-began > (3 if last else 15):
                raise ValueError("未收到新的雷达点云，请检查订阅和采集连接")
            else:
                self.stop.wait(.045)

    def _publish(self):
        builder = self.builder
        grid = builder.grid()
        track = self.track(builder.poses)
        with self.lock:
            self.cloud_preview = builder.xyz
            self.preview = dict(grid, track=track, version=self.state["id"])
            self.state.update(frames=len(builder.poses), points=len(builder.xyz),
                              free=grid["cells"]["free"], occupied=grid["cells"]["occupied"],
                              rmse=builder.error)

    def _run(self):
        problem = ""
        try:
            if self.state["mode"] == "onboard":
                from .onboard_capture import capture, sync_bag
                key = self.state.get("remote")
                if not key:
                    try:
                        key = capture(self.state["seconds"])
                    finally:
                        self.center.release_onboard()
                    with self.lock:
                        self.state.update(stage="sync", remote=key)
                dataset, quality = sync_bag(key)
                with self.lock:
                    self.state.update(stage="build", source=dataset, dataset=dataset, timing=quality)
                if any(s["gaps"] or s["lag_ms"] > 280 for s in quality.values()):
                    problem = "录包存在时间缺口或积压，请在数据中心复核"
            scans = self._live() if self.state["mode"]=="live" else bag_scans(self.state["source"])
            published = 0
            for stamp, points, gravity, total, original in scans:
                if self.stop.is_set():
                    break
                self.builder.add(stamp, points, gravity)
                with self.lock:
                    self.state.update(total=total, original=original)
                if time.monotonic()-published >= .35:
                    self._publish()
                    published = time.monotonic()
                if len(self.builder.poses) >= 12000:
                    problem = "已达到本次局部建图容量"
                    break
        except ValueError as exc:
            problem = str(exc)[:120]
        except Exception:
            logging.exception("AS2 mapping")
            problem = "点云读取或配准失败"
        finally:
            if self.state["mode"] == "live":
                result = self.center.end_mapping()
                with self.lock:
                    self.state["record_result"] = result
                if result.get("clouds") == 0 or result.get("imu") == 0:
                    problem = " · ".join(filter(None, [problem, "录包缺少点云或雷达 IMU"]))
                if result.get("error") or result.get("dropped"):
                    problem = " · ".join(filter(None, [problem, result.get("error") or
                                        f"录制队列丢弃 {result['dropped']} 条"]))
        try:
            if self.builder.poses:
                self._publish()
        except Exception:
            logging.exception("AS2 map preview")
            with self.lock:
                self.preview = self.cloud_preview = None
                self.state.update(phase="error", frames=0, points=0, message="生成栅格失败",
                                  finished_at=datetime.now(timezone.utc).isoformat())
            return
        with self.lock:
            usable = self.state["frames"] >= 3 and (self.state.get("free",0) + self.state.get("occupied",0)) > 0
            self.state.update(phase="ready" if usable else "error", finished_at=datetime.now(timezone.utc).isoformat(),
                              message=problem or ("" if usable else "连续有效点云不足，未生成地图"))

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=16)
