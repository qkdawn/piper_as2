"""Prepare an isolated Linux x86-64 RoboStack environment with a persistent archive cache."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / ".cache/ros-lab"
LOCK = HERE / "humble-linux-64.lock"
MAMBA = CACHE / "bin/micromamba"
TOOL_SHA = "701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd"
ARCHIVE = "https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.10.0-0.tar.bz2"
ARCHIVE_SHA = "9a97976244929bbae28fb1fae504e74a3e7e6d1932870e3a03321f01b7fbd07b"
POINTER = CACHE / "volatile"


def check(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"digest mismatch for {path.name}")


def obtain(url, sha, path, fetch):
    if not path.is_file():
        if not fetch:
            raise FileNotFoundError(f"missing {path.name}, run prepare.py --fetch")
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            local = Path(tmp)/"package"
            with urlopen(url, timeout=120) as res, local.open("xb") as stream:
                shutil.copyfileobj(res, stream)
            check(local, sha)
            if not path.exists():
                local.rename(path)
    check(path, sha)


def prepare(fetch):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("requires Linux x86_64 (WSL2 Ubuntu)")
    CACHE.mkdir(parents=True, exist_ok=True)
    if fetch and shutil.disk_usage(CACHE).free < 3*2**30:
        raise RuntimeError("need 3 GiB free for downloads and reserve")
    if not MAMBA.exists():
        archive = CACHE/"mamba.tar.bz2"
        obtain(ARCHIVE, ARCHIVE_SHA, archive, fetch)
        MAMBA.parent.mkdir(exist_ok=True)
        with tarfile.open(archive) as tar, MAMBA.open("xb") as f:
            shutil.copyfileobj(tar.extractfile("bin/micromamba"), f)
        MAMBA.chmod(0o755)
    check(MAMBA, TOOL_SHA)
    fingerprint = hashlib.sha256(LOCK.read_bytes()).hexdigest()
    if POINTER.exists():
        previous = Path(POINTER.read_text().strip())
        if (re.fullmatch(r"/dev/shm/as2-lab\.[a-zA-Z0-9_]+", str(previous))
                and (previous/"ros/bin/python").is_file() and (previous/"lock").exists()
                and (previous/"lock").read_text() == fingerprint):
            print("Humble prefix ready")
            return
    if shutil.disk_usage("/dev/shm").free < 6*2**30:
        raise RuntimeError("need 6 GiB free in the WSL temporary memory filesystem")

    def archive(line):
        url, sha = line.split("#")
        if not re.fullmatch(r"https://conda\.anaconda\.org/(conda-forge|robostack-humble)/(linux-64|noarch)/[A-Za-z0-9._+-]+\.(conda|tar\.bz2)", url):
            raise ValueError("invalid package URL")
        path = Path("pkgs/https")/url.removeprefix("https://")
        file = CACHE/"flat"/path
        obtain(url, sha, file, fetch)
        return path, file

    with ThreadPoolExecutor(max_workers=5) as pool:
        archives = list(pool.map(archive, LOCK.read_text().splitlines()[1:]))
    prefix = Path(tempfile.mkdtemp(prefix="as2-lab.", dir="/dev/shm"))
    try:
        for path, file in archives:
            dest = prefix/path
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.symlink_to(file)
        env = dict(os.environ, HOME=str(prefix), TMPDIR=str(prefix), MAMBA_ROOT_PREFIX=str(prefix))
        subprocess.run([MAMBA, "create", "--offline", "--no-rc", "--no-pyc", "-y", "--file", LOCK,
                        "-p", prefix/"ros"], env=env, check=True)
        (prefix/"lock").write_text(fingerprint)
        POINTER.write_text(str(prefix)+"\n")
    except BaseException:
        # Only this invocation's private mkdtemp directory. Never follow archive symlinks.
        shutil.rmtree(prefix)
        raise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch", action="store_true", help="download missing locked packages")
    prepare(p.parse_args().fetch)
