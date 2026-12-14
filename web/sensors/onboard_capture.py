"""Timed recording via the existing pinned AS2 alias. No remote file removal."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import re
import shutil
import subprocess
import tempfile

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


def capture(seconds):
    if type(seconds) is not int or not 5 <= seconds <= 120:
        raise ValueError("机载录制支持 5 至 120 秒")
    data = remote(f"cd ~/as2_platform && bash current/env.sh record {seconds}", seconds + 90)
    try:
        folder = json.loads(data.splitlines()[-1])["path"]
        if re.fullmatch(r"recordings/record-[0-9a-f]{12}", folder):
            return folder.split("/")[1]
    except (ValueError, KeyError, TypeError, IndexError):
        pass
    raise ValueError("未收到完整的机载录包报告")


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


def sync_bag(key):
    from .assets import validate_bag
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
    base = folders("recordings")[0]
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "incoming"
        stage.mkdir()
        for name, expected in files.items():
            size = int(remote(prefix + "stat -c %s " + name, 15))
            if size <= 0 or shutil.disk_usage(base).free < size + 1024**3:
                raise ValueError("同步空间不足或机载文件为空")
            file = stage / name
            with file.open("xb") as output:
                remote(prefix + "cat " + name, 1200, output)
            digest = hashlib.sha256()
            with file.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024**2), b""):
                    digest.update(chunk)
            if size != file.stat().st_size or digest.hexdigest() != expected:
                raise ValueError("机载录包校验失败，已保留机载原件")
        validate_bag(stage)
        quality = timing(stage)
        (stage / "transfer.json").write_text(json.dumps(dict(remote=key, sha256=files, timing=quality)), encoding="utf8")
        dataset = datetime.now(timezone.utc).strftime("as2-%Y%m%dT%H%M%S-%fZ")
        stage.rename(base / dataset)
        return dataset, quality
