"""Read-only Linux probe. Sent on SSH stdin with a fixed list of units and files."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


def run(*args):
    p = subprocess.run(args, capture_output=True, timeout=5, encoding="utf8", errors="replace")
    if p.returncode and not p.stdout:
        raise ValueError(p.stderr.strip()[:240] or "exit %s" % p.returncode)
    return p.stdout.strip()


def process(root, pid, link, entry):
    proc = Path("/proc") / pid
    args = (proc/"cmdline").read_bytes().decode(errors="replace").split("\0")
    for arg in args:
        if Path(arg).name != entry:
            continue
        path = Path(arg)
        if not path.is_absolute():
            path = Path(os.readlink(proc/"cwd")) / path
        # Resolving a mutable symlink today cannot identify yesterday's process.
        if path.parent == root/link:
            return None, "PID %s 启动参数仅指向可变链接 %s" % (pid, link)
        if path.parent.parent == root and path.resolve() == path and path.is_file():
            return path.parent.name, "PID %s · %s" % (pid, path)
    return None, "PID %s 缺少固定发布路径" % pid


def service(root, row, item, logs):
    unit = item["unit"]
    scope = [] if unit == "as2-onboard.service" else ["--user"]
    if logs:
        try:
            row["logs"] = run("journalctl", *scope, "-u", unit, "-n", "30", "--no-pager",
                              "--output=short-iso")[-6000:]
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            row["errors"].append(str(exc))
    raw = run("systemctl", *scope, "show", unit, "-p", "ActiveState", "-p", "LoadState", "-p", "MainPID")
    info = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    if info.get("LoadState") != "loaded":
        raise ValueError("LoadState=" + info.get("LoadState", "unknown"))
    row["state"] = info["ActiveState"]
    pid = info.get("MainPID", "0")
    if item["entry"] and pid.isdecimal() and int(pid) > 0:
        row["running"], row["evidence"] = process(root, pid, item["link"], item["entry"])


def installed(root, row, item):
    link = root/item["link"]
    target = os.readlink(link)
    if not re.fullmatch(r"(?:releases/)?[a-zA-Z0-9][a-zA-Z0-9_.-]*", target):
        raise ValueError("非标准发布路径")
    folder = root/target
    if folder.resolve(strict=True) != folder or not folder.is_dir():
        raise ValueError("发布路径无效")
    row["installed"] = target
    if item.get("summary"):
        return
    names = set(item["names"])
    if item["id"] == "nav":
        manifest = folder/"SHA256SUMS"
        if manifest.is_symlink() or manifest.stat().st_size > 262144:
            raise ValueError("导航清单无效")
        raw = manifest.read_bytes()
        expected = {}
        for line in raw.decode().splitlines():
            digest, name = line.split("  ", 1)
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
                raise ValueError("导航文件名无效")
            expected[name] = digest
        names.update(expected)
        if target != "nav-" + hashlib.sha256(raw).hexdigest()[:16]:
            row["errors"].append("导航版本与清单摘要不符")
    hashes = {}
    for name in names:
        path = folder/name
        if path.is_symlink() or not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1048576), b""):
                digest.update(block)
        hashes[name] = digest.hexdigest()
    if item["id"] == "nav" and expected != hashes:
        row["errors"].append("导航清单与实际文件不符")
    if os.readlink(link) != target:
        raise ValueError("查询期间发布链接已切换，请重新读取")
    if item.get("compact"):
        raw = "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))
        row["digest"] = hashlib.sha256(raw.encode()).hexdigest()
    else:
        row["hashes"] = hashes


def recovery(root, key):
    if key == "install":
        path = root/"previous"
        value = os.readlink(path) if path.is_symlink() else ""
        if re.fullmatch(r"releases/[A-Za-z0-9][A-Za-z0-9_.-]*", value) and path.is_dir() and path.resolve() == root/value:
            if (root/"current").resolve() != path.resolve():
                return value, "采集锁空闲时可恢复 previous，按需执行"
        return None, "无独立的 previous 版本"
    if key == "nav":
        link = root/"logs/navigation-previous-snapshot"
        snap = os.readlink(link) if link.is_symlink() else ""
        if not re.fullmatch(r"navigation-snapshot-nav-[a-f0-9]{16}-[A-Za-z0-9]{8}", snap):
            return None, "缺少有效导航快照"
        folder = root/"logs"/snap
        if folder.resolve() != folder or not (folder/"previous-link").is_file():
            return None, "导航快照不可用"
        value = (folder/"previous-link").read_text().strip()
        if not re.fullmatch(r"nav-(?:[a-f0-9]{16}|web-[a-f0-9]{12})", value):
            return None, "快照中没有上一版"
        previous = root/value
        if not previous.is_dir() or previous.resolve() != previous or (root/"navigation-current").resolve() == previous:
            return None, "上一版不可用或已恢复"
        if not all((folder/n).is_file() for n in ("SHA256SUMS", "release.SHA256SUMS", "active", "enabled")):
            return None, "快照不完整"
        return value, "回退时校验当前版本、快照和旧文件，恢复原服务状态"
    if key == "slam":
        return None, "仅激活失败时由原脚本恢复，无手动回退入口"
    return None, "无独立回退入口"


def probe(items, log_id):
    root = Path.home()/"as2_platform"
    result = {"modules": {}, "host": os.uname().nodename}
    for item in items:
        key = item["id"]
        row = result["modules"][key] = {"errors": []}
        if item["unit"]:
            try:
                service(root, row, item, log_id == key)
            except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                row["errors"].append(str(exc))
        if item["link"]:
            try:
                row["previous"], row["rollback"] = recovery(root, key)
            except (OSError, ValueError, RuntimeError) as exc:
                row["errors"].append(str(exc))
            try:
                installed(root, row, item)
            except (OSError, ValueError, RuntimeError) as exc:
                row["errors"].append(str(exc))
    try:
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        result["resources"] = dict(load="%.2f" % os.getloadavg()[0],
                                   memory="%.2f GiB" % (int(mem["MemAvailable"].split()[0])/2**20),
                                   disk="%.2f GiB" % (shutil.disk_usage(root).free/2**30))
    except (OSError, ValueError, KeyError) as exc:
        result["error"] = str(exc)
    print(json.dumps(result))
