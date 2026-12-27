"""Build upstream KCP for the local SSH ProxyCommand and stage the same C sources on Orin."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / ".cache/ikcp-1.7.1"
REVISION = "8004f7eba5d1bf33f0691eef5f887f2cd3140cb5"
SOURCE_FILES = tuple(SOURCE / name for name in ("ikcp.c", "ikcp.h", "LICENSE"))


def build():
    if not SOURCE.is_dir():
        subprocess.run(["git", "-c", "core.autocrlf=false", "clone", "--depth", "1", "--branch",
                        "1.7.1", "https://github.com/skywind3000/kcp.git", str(SOURCE)], check=True)
    git = ["git", "-C", str(SOURCE)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != REVISION:
        raise ValueError("Unexpected KCP revision")
    subprocess.run([*git, "diff", "--quiet", REVISION, "--", *(p.name for p in SOURCE_FILES)], check=True)
    name = "ikcp.dll" if os.name == "nt" else "libikcp.so"
    subprocess.run([os.environ.get("CC", "gcc"), "-shared", "-O2", "-fPIC", "ikcp.c", "-o", name],
                   cwd=SOURCE, check=True)


if __name__ == "__main__":
    build()
