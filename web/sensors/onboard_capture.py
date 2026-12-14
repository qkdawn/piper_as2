"""Timed recording via the existing pinned AS2 alias. No remote file removal."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile

from file_digest import sha256
from resource_store import folders
from .bags import bag_files

SSH = ["ssh.exe", "-T", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
       "-o", "ForwardAgent=no", "-o", "ConnectTimeout=6", "as2-edu"]


def remote(command, timeout, output=subprocess.PIPE):
    try:
        return subprocess.run(SSH + [command], stdin=subprocess.DEVNULL, stdout=output,
                              stderr=subprocess.PIPE, check=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("机载任务未确认，请检查有线连接、机载日志和空间") from exc


def fetch_part(prefix, file, size, timeout):
    if type(size) is not int or size <= 0 or shutil.disk_usage(file.parent).free < size + 1024**3:
        raise ValueError("同步空间不足或机载文件为空")
    with file.open("xb") as output:
        remote(prefix + "cat " + file.name, timeout, output)
    if file.stat().st_size != size:
        raise ValueError("分片长度不符，已保留机载原件")


def capture(seconds, stage, progress):
    """Read rotation notifications without blocking the recorder on a slow copy."""
    if type(seconds) is not int or not 5 <= seconds <= 120:
        raise ValueError("机载录制支持 5 至 120 秒")
    reader, writer = os.pipe()

    def record():
        with os.fdopen(writer, "wb", buffering=0) as output:
            remote(f"cd ~/as2_platform && AS2_SPLIT_RECORD=1 bash current/env.sh record {seconds}",
                   seconds + 90, output)

    received = parts = 0
    key = pending = None

    def prefetch(job, file, size):
        nonlocal received, parts
        try:
            fetch_part(f"cd ~/as2_platform/recordings/{job} && ", file, size, 30)
        except (ValueError, OSError):
            file.unlink(missing_ok=True)
            return
        parts += 1
        received += file.stat().st_size
        progress(parts=parts, received=received, remote=job)

    with ThreadPoolExecutor(max_workers=2) as pool, os.fdopen(reader, "rb") as events:
        recording = pool.submit(record)
        last = None
        for line in events:
            try:
                last = json.loads(line)
            except ValueError:
                continue
            if isinstance(last, dict) and isinstance(last.get("preview"), str) and len(last["preview"]) <= 49152:
                try:
                    raw = base64.b64decode(last["preview"], validate=True)
                except ValueError:
                    continue
                if raw and len(raw)%12 == 0 and hashlib.sha256(raw).hexdigest() == last.get("sha"):
                    progress(preview=last["preview"])
                continue
            if not isinstance(last, dict) or "sealed" not in last or recording.done():
                continue
            name = last["sealed"]
            match = re.fullmatch(r"(record-[0-9a-f]{12})_[0-9]+[.]db3", str(name))
            if not match or (key and key != match[1]):
                continue
            key = match[1]
            file = stage / name
            # Drain preview events even when a large SQLite copy is slow.
            # The final manifest catches skipped or interrupted prefetches.
            if not file.exists() and (not pending or pending.done()):
                pending = pool.submit(prefetch, key, file, last.get("size"))
        recording.result()
        if pending:
            pending.result()
    folder = last.get("path") if isinstance(last, dict) else None
    if not isinstance(folder, str) or not re.fullmatch(r"recordings/record-[0-9a-f]{12}", folder):
        raise ValueError("未收到完整的机载录包报告")
    if key and folder != "recordings/" + key:
        raise ValueError("机载录包编号发生变化")
    return folder.split("/")[1]


def timing(folder):
    from .bag_quality import CLOUD_TOPIC, IMU_TOPIC, LIMIT_MS, timing_rows
    streams = {CLOUD_TOPIC:"cloud", IMU_TOPIC:"imu"}
    report = {}
    for topic, arrival, stamp in timing_rows(bag_files(folder)):
        kind = streams[topic]
        stats = report.setdefault(kind,dict(first=stamp,arrival=arrival,count=0,gaps=0,max_ms=0))
        if stats["count"]:
            delta = (stamp - stats["last"])/1e6
            stats["gaps"] += int(not 0 < delta <= LIMIT_MS[kind])
            stats["max_ms"] = max(stats["max_ms"], round(delta,2))
        stats["last"] = stamp
        stats["count"] += 1
        stats["lag_ms"] = round(((arrival-stats["arrival"])-(stamp-stats["first"]))/1e6,2)
    if len(report) != 2 or any(s["count"] < 2 for s in report.values()):
        raise ValueError("缺少有效点云或 IMU 数据")
    return report


def manifest(key):
    if not isinstance(key, str) or not re.fullmatch(r"record-[0-9a-f]{12}", key):
        raise ValueError("机载录包编号无效")
    prefix = f"cd ~/as2_platform/recordings/{key} && "
    manifest = remote(prefix + "sha256sum metadata.yaml *.db3", 120).decode("ascii").splitlines()
    files = {}
    for line in manifest:
        item = re.fullmatch(r"([a-f0-9]{64})  (metadata[.]yaml|[a-zA-Z0-9_][a-zA-Z0-9_.-]*[.]db3)", line)
        if not item or item[2] in files:
            raise ValueError("机载录包文件清单异常")
        if Path(item[2]).is_reserved():
            raise ValueError("机载录包文件名无效")
        files[item[2]] = item[1]
    if len(files) < 2 or "metadata.yaml" not in files:
        raise ValueError("机载录包分片不完整")
    return prefix, files


def sync_bag(key, *, seconds=None, progress=lambda **changes: None):
    from .assets import validate_bag
    base = folders("recordings")[0]
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "incoming"
        stage.mkdir()
        if key is None:
            key = capture(seconds, stage, progress)
        progress(stage="sync", remote=key)
        prefix, files = manifest(key)
        if any(p.name not in files for p in stage.iterdir()):
            raise ValueError("预传分片与最终清单不一致")
        checked = received = 0
        for name, expected in files.items():
            file = stage / name
            if file.exists():
                with file.open("rb") as stream:
                    valid = sha256(stream) == expected
                if not valid:
                    file.unlink()
            if not file.exists():
                size = int(remote(prefix + "stat -c %s " + name, 15))
                fetch_part(prefix, file, size, 1200)
                with file.open("rb") as stream:
                    if sha256(stream) != expected:
                        raise ValueError("机载录包校验失败，已保留机载原件")
            if name != "metadata.yaml":
                checked += 1
                received += file.stat().st_size
                progress(checked=checked, part_count=len(files)-1, verified_bytes=received)
        validate_bag(stage)
        quality = timing(stage)
        (stage / "transfer.json").write_text(json.dumps(dict(remote=key, sha256=files, timing=quality)), encoding="utf8")
        dataset = datetime.now(timezone.utc).strftime("as2-%Y%m%dT%H%M%S-%fZ")
        stage.rename(base / dataset)
        return dataset, quality
