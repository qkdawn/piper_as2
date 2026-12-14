"""Provision the read-only acquisition environment without modifying the WebRTC venv."""

import os
import subprocess
import shutil
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
SDK = "814556d15970dd2ecf1c9984e845ca02ab07e206"
VENV = BASE / ".venv-dds310"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*cmd):
    subprocess.run(cmd, cwd=BASE, check=True)


def main():
    os.environ["UV_CACHE_DIR"] = str(BASE / ".cache/uv-sensors")
    os.environ["UV_PYTHON_INSTALL_DIR"] = str(BASE / ".cache/python-sensors")
    if not PYTHON.exists():
        run("uv", "venv", "--no-project", "--python", "3.10", str(VENV))
    run("uv", "pip", "install", "--python", str(PYTHON), "-r", "requirements-dds.txt")
    run(str(PYTHON), "-B", "script/setup-zenoh.py")
    sdk = BASE / ".cache/sdk2py"
    if not sdk.exists():
        run(
            "git",
            "clone",
            "--filter=blob:none",
            "--no-checkout",
            "https://github.com/unitreerobotics/unitree_sdk2_python.git",
            str(sdk),
        )
        run("git", "-C", str(sdk), "checkout", "--detach", SDK)
    if subprocess.check_output(["git", "-C", str(sdk), "rev-parse", "HEAD"], text=True).strip() != SDK:
        raise SystemExit(
            "The local SDK checkout has a different revision. Preserve it and restore the pinned checkout."
        )
    run(
        shutil.which("npm.cmd" if os.name == "nt" else "npm") or "npm",
        "install",
        "--prefix",
        ".cache/sensors/assets",
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        "--cache",
        ".cache/npm",
        "--registry=https://registry.npmjs.org",
        "three@0.180.0",
    )
    run(
        str(PYTHON),
        "-c",
        "import sys;sys.path.insert(0,'web');import sensors.schema,zenoh,av;print('AS2 DDS ready')",
    )


if __name__ == "__main__":
    main()
