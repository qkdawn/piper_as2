"""One local mapping task. Only an explicit save creates a persistent map."""
from datetime import datetime, timezone
from io import BytesIO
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
import walk
from as2_slam import PCD
from .local_map import encode_map, ply_header
from .mapping import Builder, bag_scans
from .bags import valid_dataset
from .collector import LASER_IMU
from .schema import CLOUD, root

FILES = ("map.pgm", "map.yaml", "grid.json", "map.ply", "info.json", "poses.json")


def live_scan(center):
    # Take references under the short collector lock. NumPy work never runs on its thread.
    with center.state_lock:
        state, cloud = center.state, center.cloud
        source = state.get("source")
        if source not in ("wifi", "wired"):
            raise ValueError("请先连接含雷达点云的 CycloneDDS")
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
    h, w = pixels.shape
    x, y = meta["origin"]
    (folder/"map.pgm").write_bytes(f"P5\n{w} {h}\n255\n".encode()+pixels[::-1].tobytes())
    (folder/"map.yaml").write_text(
        f"image: map.pgm\nmode: trinary\nresolution: {meta['resolution']}\norigin: [{x:.4f}, {y:.4f}, 0.0]\n"
        "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n", encoding="ascii")
    (folder/"map.ply").write_bytes(encode_map(xyz))
    for filename, obj in (("grid.json", meta), ("info.json", info), ("poses.json", poses)):
        (folder/filename).write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False), encoding="utf8")


class Maps:
    def __init__(self, center, folder=root/"sensor-maps"):
        self.center, self.folder = center, folder
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.state = {"phase":"idle"}
        self.preview = self.cloud_preview = self.builder = None

    def directory(self, key):
        if key == "walk":
            return walk.MAP
        if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("地图编号无效")
        path = self.folder/key
        if (not path.is_dir() or path.resolve() != self.folder.resolve()/key
                or any((path/name).is_symlink() for name in FILES)):
            raise ValueError("找不到地图")
        return path

    def catalog(self):
        result = []
        for entry in self.folder.glob("*"):
            try:
                if entry.suffix == ".pcd" and PCD.fullmatch(entry.stem) and not entry.is_symlink():
                    created = datetime.fromtimestamp(entry.stat().st_mtime, timezone.utc)
                    result.append(dict(id=entry.stem, mode="pcd", created=created.isoformat(),
                                       name="机载点云 " + entry.stem[4:12]))
                    continue
                info = json.loads((self.directory(entry.name)/"info.json").read_bytes())
                if isinstance(info, dict) and info.get("id") == entry.name:
                    result.append(info)
            except (OSError, ValueError):
                continue
        result.sort(key=lambda rec:rec.get("created",""), reverse=True)
        if (walk.MAP/"grid.json").is_file():
            result.append(dict(id="walk", name="真实栅格地图", mode="reference"))
        return result

    def grid(self, key):
        with self.lock:
            if key == self.state.get("id") and self.preview and self.state["phase"] != "saved":
                return self.preview
        folder = self.directory(key)
        if key == "walk":
            data = walk.page_data(folder)
            data["cells"] = {name:data["pixels"].count(value) for name,value in
                             [("occupied",0),("unknown",127),("free",254)]}
            return data
        data = walk.read_map(folder, max_cells=Builder.size**2)
        poses = json.loads((folder/"poses.json").read_bytes())
        data["cells"] = json.loads((folder/"grid.json").read_bytes())["cells"]
        data["track"] = self.track(poses)
        return data

    def cloud(self, key):
        with self.lock:
            if key == self.state.get("id") and self.preview and self.state["phase"] != "saved":
                return self.cloud_preview.tobytes()
        data = (self.directory(key)/"map.ply").read_bytes()
        head, _, values = data.partition(b"end_header\n")
        if len(values)%12 or not values or not data.startswith(ply_header(len(values)//12)):
            raise ValueError("点云格式不支持")
        return values

    def export(self, key):
        directory = self.directory(key)
        out = BytesIO()
        with ZipFile(out,"w",compression=ZIP_DEFLATED) as z:
            for name in FILES:
                if (directory/name).is_file():
                    z.write(directory/name, name)
        return out.getvalue()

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
                if mode not in ("live","offline"):
                    raise ValueError("请选择建图模式")
                source = data.get("dataset")
                if mode == "live":
                    session = self.center.thread
                    if live_scan(self.center) is None:
                        raise ValueError("请等待雷达点云")
                    self.session = session
                    source = self.center.state.get("source")
                elif not valid_dataset(source):
                    raise ValueError("请选择录包")
                self.builder = Builder(resolution)
                self.preview = self.cloud_preview = None
                self.state = dict(id=uuid4().hex, mode=mode, source=source, resolution=resolution,
                                  phase="running", frames=0, points=0, message="")
                self.stop.clear()
                self.thread = threading.Thread(target=self._run, daemon=True, name="as2-local-map")
                self.thread.start()
            elif not state.get("id") or data.get("id") != state["id"]:
                raise ValueError("建图任务已变化，请刷新")
            elif op == "stop" and state["phase"] == "running":
                state["phase"] = "stopping"
                self.stop.set()
            elif op == "discard" and state["phase"] in ("ready","error","saved"):
                self.state = dict(phase="idle")
                self.builder = self.preview = self.cloud_preview = None
            elif op == "save" and state["phase"] == "ready":
                name = data.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
                    raise ValueError("地图名称需要 1 至 50 个字符")
                self.folder.mkdir(parents=True, exist_ok=True)
                info = dict(state, name=name.strip(), created=datetime.now(timezone.utc).isoformat(),phase="saved")
                # Publish only a complete set of files. A failed save retains the in-memory preview.
                with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
                    stage = Path(tmp)/"map"
                    stage.mkdir()
                    write_map(stage, info, self.preview, self.builder.xyz, self.builder.poses)
                    walk.read_map(stage, max_cells=Builder.size**2)
                    stage.rename(self.folder/state["id"])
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
        try:
            if self.builder.poses:
                self._publish()
        except Exception:
            logging.exception("AS2 map preview")
            with self.lock:
                self.preview = self.cloud_preview = None
                self.state.update(phase="error", frames=0, points=0, message="生成栅格失败")
            return
        with self.lock:
            usable = self.state["frames"] >= 3 and (self.state.get("free",0) + self.state.get("occupied",0)) > 0
            self.state.update(phase="ready" if usable else "error",
                              message=problem or ("" if usable else "连续有效点云不足，未生成地图"))

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
