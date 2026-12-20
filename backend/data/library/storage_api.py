"""Dashboard data management. Only explicit recording IDs, never client paths."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from communication.http.local_http import json_body
from pydantic import BaseModel, ConfigDict, Field
from runtime.config.runtime_config import ROOT
from data.library.resource_store import roots

if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from script.data import as2_storage as storage
from data.library.storage_link import StorageBusy, transport

router = APIRouter(prefix="/api/storage")
transfer = Lock()


def replicas():
    # The catalog can also point to a user-selected storage disk.
    found = dict(storage.copies(storage.ARCHIVE))
    for base in roots():
        for child in (base / "orin-backups").glob("*"):
            if child.is_dir() and not child.is_symlink():
                found.setdefault(child.name, child)
        for child in (base / "recordings").glob("rosbag2_as2_*"):
            if child.is_dir() and not child.is_symlink():
                found.setdefault(child.name[len("rosbag2_as2_"):], child)
        for marker in (base / "recordings").glob("*/transfer.json"):
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("remote"), str):
                    found.setdefault(data["remote"], marker.parent)
            except (ValueError, OSError):
                continue
    return found


def local_size(folder):
    return sum((Path(base) / name).stat().st_size for base, _, files in os.walk(folder)
               for name in files if not (Path(base) / name).is_symlink())


def computer():
    base = roots()[0]
    disk = shutil.disk_usage(base)
    groups = {}
    rows = []
    details = {}
    for name in ("recordings", "maps", "indexes", "simulations", "orin-backups"):
        parent = base / name
        if not parent.is_dir() or parent.is_symlink():
            continue
        if name != "recordings":
            groups[name] = local_size(parent)
            continue
        for folder in parent.iterdir():
            if folder.is_dir() and not folder.is_symlink():
                rows.append([local_size(folder), folder.name, "LOCAL"])
                details[folder.name] = storage.agent.details(folder)
    downloads = {p.name: local_size(p) for p in (base / "orin-backups").glob("*")
                 if p.is_dir() and not p.is_symlink()}
    return dict(total=disk.total, free=disk.free, rows=sorted(rows, reverse=True), downloads=downloads,
                groups=groups, details=details, location=str(base))


@router.post("/scan/{source}")
def scan(source: Literal["local", "orin"], request: Request):
    try:
        if source == "local":
            return computer()
        with transport(request) as (remote, channel):
            data = remote("overview")
            data["channel"] = channel
        copies = replicas()
        for _, key, _ in data["rows"]:
            if key in copies:
                data["details"][key]["copy"] = str(copies[key])
        return data
    except StorageBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, ValueError, subprocess.SubprocessError, SystemExit) as exc:
        message = "请连接 AS2 并检查机载存储服务，或接入网线" if source == "orin" else "本机资源目录不可用"
        raise HTTPException(503, message) from exc


class Recording(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["rtc", "ssh"] | None = None
    key: str = Field(pattern=r"^(record|paced|capture|static)-[A-Za-z0-9_-]+$", max_length=128)


@router.post("/recording/{action}")
def recording(action: Literal["verify", "backup"], request: Request):
    try:
        body = json_body(request, Recording)
    except ValueError:
        raise HTTPException(400, "无效录包编号") from None
    if not transfer.acquire(blocking=False):
        raise HTTPException(409, "已有备份或校验任务正在进行")
    try:
        key = body.key
        target = replicas().get(key)
        if action == "backup" and target:
            raise HTTPException(409, "发现已有副本，请刷新后校验")
        if action == "verify" and not target:
            raise HTTPException(409, "未找到本机副本，请刷新列表")
        with transport(request, body.channel) as (remote, _):
            if action == "backup":
                base = roots()[0]
                if remote("bytes", key) > shutil.disk_usage(base).free:
                    raise HTTPException(409, "本机资源盘空间不足，请更换存储目录")
            hashes = remote("manifest", key)
            if action == "backup":
                # Standard ROS bags enter the existing resource catalog. Other formats retain every original file.
                bag = "metadata.yaml" in hashes and any(n.endswith(".db3") for n in hashes) and all(
                    n == "metadata.yaml" or n.endswith(".db3") for n in hashes)
                target = base / "recordings" / ("rosbag2_as2_" + key) if bag else base / "orin-backups" / key
                storage.backup(key, target, hashes, fetch=remote)
            else:
                storage.verify(target, hashes)
        return dict(copy=str(target), files=len(hashes))
    except (OSError, ValueError, subprocess.SubprocessError, SystemExit) as exc:
        raise HTTPException(409, "未能完成传输或校验，请检查连接、可用空间及录包状态") from exc
    finally:
        transfer.release()


class SelectedRecording(Recording):
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: Literal["permanently-delete-onboard"]


@router.post("/delete-selected")
def delete_selected(request: Request):
    try:
        item = json_body(request, SelectedRecording)
    except ValueError:
        raise HTTPException(400, "请重新选择并确认机载录包") from None
    if not transfer.acquire(blocking=False):
        raise HTTPException(409, "请等待当前操作完成")
    try:
        with transport(request, item.channel) as (remote, _):
            return remote("delete_selected", item.key, expected=item.version)
    except (OSError, ValueError, subprocess.SubprocessError, SystemExit) as exc:
        raise HTTPException(409, "无法确认删除结果，请刷新并检查录包是否在用或已变化") from exc
    finally:
        transfer.release()
