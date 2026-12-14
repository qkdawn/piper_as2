"""One paired Zenoh peer. Only complete, verified bags become visible to the catalog."""
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path
import shutil
import threading

import zenoh
from . import task_link

from .bags import DATA, open_recording, valid_dataset


def download(state, root, read, progress):
    name = state["name"]
    if not valid_dataset(name) or len(state["files"]) != 2:
        raise ValueError("无效的机载清单")
    target = root / name
    partial = root / ("." + name + ".partial")
    folder = target if target.exists() else partial
    if folder.is_symlink():
        raise ValueError("拒绝链接目录")
    folder.mkdir(parents=True, exist_ok=True)
    done = 0
    for index, filename in enumerate((name + ".db3", "metadata.yaml")):
        path = folder / filename
        size, expected = state["files"][index]
        offset = path.stat().st_size if path.exists() else 0
        if path.is_symlink() or offset > size or not 0 < size <= 256 * 1024**3:
            raise ValueError("文件大小或位置异常")
        if offset != size:
            if folder == target:
                raise ValueError("本地同名录包冲突")
            if shutil.disk_usage(root).free < size - offset + 1024**3:
                raise ValueError("目标磁盘空间不足，需额外保留 1 GiB")
            with path.open("ab") as output:
                for block in read(index, offset):
                    if output.tell() + len(block) > size:
                        raise ValueError("数据超过清单大小")
                    output.write(block)
                    progress(done + output.tell())
        digest = hashlib.sha256()
        with path.open("rb") as src:
            for block in iter(lambda: src.read(1024**2), b""):
                digest.update(block)
            if src.tell() != size:
                raise OSError("下载中断")
        if digest.hexdigest() != expected:
            if folder == partial:
                path.unlink()
            raise ValueError("校验失败，请重试")
        done += size
    with open_recording(folder / (name + ".db3")) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("录包数据库损坏")
    if folder == partial:
        partial.rename(target)


class Tasks:
    def __init__(self, host=None, wifi=None, root=DATA):
        self.wifi = wifi
        self.root = Path(root)
        self.host = host
        self.state = dict(phase="offline", error="请检查 Wi-Fi 和机载 Zenoh 配对")
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.retry = threading.Event()
        self.peer = None
        self.keys = Path(__file__).resolve().parents[2]/".cache"/"task-link"/"client"
        self.paired = bool(host and wifi and (self.keys/"key.pem").is_file())
        if self.paired:
            threading.Thread(target=self.poll, daemon=True).start()

    def request(self, *args):
        if self.peer is None:
            self.peer = task_link.session(self.keys, self.host, self.wifi)
        return json.loads(task_link.query(self.peer, *args))

    def sync(self):
        state = self.state
        name = state["name"]
        if not valid_dataset(name):
            raise ValueError("无效的任务名称")
        self.state = dict(state, phase="syncing", received=0)

        def blocks(index, offset):
            size = state["files"][index][0]
            while offset < size and not self.closed.is_set():
                block = task_link.query(self.peer, "read", name, index, offset)
                if len(block) != min(size - offset, task_link.BLOCK):
                    raise OSError("分块长度异常")
                yield block
                offset += len(block)

        download(state, self.root, blocks, lambda n: self.state.update(received=n))
        if state["phase"] == "ready":
            self.state = self.request("ack", name)
        else:
            self.state = state

    def poll(self):
        while not self.closed.is_set():
            with self.lock:
                try:
                    requested = self.retry.is_set()
                    self.retry.clear()
                    self.state = self.request("status")
                    if self.state["phase"] == "ready" or (
                            requested and self.state["phase"] == "synced"):
                        self.sync()
                except (ValueError, OSError, sqlite3.Error, zenoh.ZError) as exc:
                    if self.peer is not None:
                        self.peer.close()
                        self.peer = None
                    if self.state["phase"] == "syncing":
                        self.state = dict(self.state, phase="retry", error=str(exc))
                    else:
                        self.state = dict(phase="offline", error=f"Wi-Fi 未连通机载 Zenoh（{self.host}:7448），正在重试")
            self.retry.wait(10 if self.state["phase"] in ("offline", "retry") else 2)

        if self.peer is not None:
            self.peer.close()

    def action(self, data):
        if not self.paired:
            raise ValueError("未配置机载连接")
        if not self.lock.acquire(timeout=1):
            raise ValueError("正在查询或同步，请稍后再试")
        try:
            action = data.get("action")
            if action == "start":
                seconds, body = data.get("seconds"), data.get("body")
                if type(seconds) != int or not 5 <= seconds <= 3600 or type(body) != bool:
                    raise ValueError("时长应为 5 至 3600 秒")
                name = datetime.now(timezone.utc).strftime("as2-%Y%m%dT%H%M%S-%fZ")
                self.state = self.request("start", name, seconds, int(body))
            elif action in ("stop", "sync") and valid_dataset(data.get("name")):
                name = data["name"]
                if name != self.state.get("name"):
                    raise ValueError("任务已变更")
                if action == "stop":
                    self.state = self.request("stop", name)
                elif self.state["phase"] in ("retry", "synced", "ready"):
                    self.retry.set()
                else:
                    raise ValueError("录包尚未完成")
            else:
                raise ValueError("任务参数错误")
            return self.state
        except (OSError, zenoh.ZError) as exc:
            raise ValueError("机载连接失败，请等待重连并核对任务状态") from exc
        finally:
            self.lock.release()
