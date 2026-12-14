"""Single durable capture, run as the unprivileged SSH user via systemd."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HOME = Path.home() / "as2_platform"
ROOT = HOME / "recordings"
UNIT = "as2-task.service"
STATE = HOME / "logs/task.json"
RESERVE = 2 * 1024**3


def save(state):
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state))
    temp.replace(STATE)


def status():
    result = json.loads(STATE.read_text()) if STATE.exists() else {"phase": "idle"}
    if result["phase"] in ("starting", "recording", "closing"):
        if subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode:
            result.update(phase="failed", error="采集进程已中断，保留机载文件")
    result["free"] = shutil.disk_usage(ROOT).free
    return result


def start(name, seconds, body):
    if not 5 <= seconds <= 3600 or body not in ("0", "1"):
        raise ValueError("invalid capture options")
    with (HOME / "logs/task.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = status()
        if state.get("name") == name:
            return
        if state["phase"] not in ("idle", "failed", "synced"):
            raise ValueError("请先结束采集并同步上一份数据")
        if state["free"] < RESERVE + 128 * 1024**2:
            raise ValueError("机载空间不足")
        if (ROOT / name).exists():
            raise ValueError("任务已存在")
        initial = dict(phase="starting", name=name, limit=seconds, body=body == "1")
        save(initial)
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit", UNIT,
                        "--property=RuntimeMaxSec=" + str(seconds + 300),
                        "bash", str(HOME / "current/env.sh"), "task", name], check=True)


def capture(name):
    import paced
    state = json.loads(STATE.read_text())
    if state["name"] != name or state["phase"] != "starting":
        raise ValueError("stale task")
    folder = ROOT / name
    started = time.monotonic()
    last = 0

    def update(seen, final=False):
        nonlocal last
        elapsed = time.monotonic() - started
        if not final and elapsed - last < .5:
            return False
        last = elapsed
        free = shutil.disk_usage(ROOT).free
        state.update(phase="recording", seconds=round(elapsed, 1),
                     frames=seen.get("cloud", {}).get("count", 0),
                     imu=seen.get("imu", {}).get("count", 0),
                     size=sum(x["payload_bytes"] for x in seen.values()))
        save(state)
        if free < RESERVE:
            state["warning"] = "机载剩余空间不足，提前停止"
            return True
        return elapsed >= state["limit"] or (folder / "stop").exists()

    try:
        seen = {}
        def progress(metrics):
            nonlocal seen
            seen = metrics
            return update(metrics)
        paced.main(folder, state["body"], progress)
        update(seen, final=True)
        if state["body"] and any(not seen.get(t) for t in ("/lf/lowstate", "/lf/sportmodestate")):
            state["warning"] = (state.get("warning", "") + " 部分机身话题缺失").strip()
        state.update(phase="closing")
        save(state)
        files = []
        for path in (folder / (name + ".db3"), folder / "metadata.yaml"):
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024**2), b""):
                    digest.update(block)
            files.append([path.stat().st_size, digest.hexdigest()])
        state.update(phase="ready", files=files, size=sum(item[0] for item in files))
    except Exception as exc:
        state.update(phase="failed", error=str(exc)[:200])
        raise
    finally:
        save(state)


def command(action, name="", *args):
    if action != "status" and not re.fullmatch(r"as2-\d{8}T\d{6}-\d{6}Z", name):
        raise ValueError("invalid task id")
    if action == "start":
        start(name, int(args[0]), args[1])
    elif action != "status":
        state = status()
        if name != state.get("name"):
            raise ValueError("任务已变更")
        folder = ROOT / name
        if action == "stop" and state["phase"] == "recording":
            (folder / "stop").touch()
        elif action == "read" and state["phase"] in ("ready", "synced"):
            index, offset = map(int, args)
            if index not in (0, 1) or not 0 <= offset <= state["files"][index][0]:
                raise ValueError("invalid range")
            with (folder / (name + ".db3" if index == 0 else "metadata.yaml")).open("rb") as src:
                src.seek(offset)
                shutil.copyfileobj(src, sys.stdout.buffer, 1024**2)
            return
        elif action == "ack" and state["phase"] == "ready":
            state.update(phase="synced")
            save(state)
        else:
            raise ValueError("当前阶段无法执行此操作")
    print(json.dumps(status()))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        command(*sys.argv[1:])
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}))
