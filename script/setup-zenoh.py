"""Install a verified standalone Zenoh bridge into the ignored project cache only."""

import argparse, hashlib, io, json, os, platform, subprocess, tempfile, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def install(kind, archive, linux_arch=None, output=None):
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    target = arch + ("-pc-windows-msvc" if os.name == "nt" else "-unknown-linux-gnu")
    if linux_arch:
        target = linux_arch + "-unknown-linux-gnu"
    packages = json.loads((ROOT / "deploy/zenoh/releases.json").read_text(encoding="utf-8-sig"))
    name = f"zenoh-plugin-{kind}-1.10.2-{target}-standalone.zip"
    package = packages[name]
    dest = output or ROOT / f".cache/zenoh/{kind}-release"
    dest.mkdir(parents=True, exist_ok=True)
    if archive:
        data = archive.read_bytes()
    else:
        for url in (package["api"], package["url"]):
            try:
                req = urllib.request.Request(
                    url, headers={"Accept": "application/octet-stream", "User-Agent": "AS2-setup"}
                )
                with urllib.request.urlopen(req, timeout=60) as response:
                    data = response.read(24 * 1024 * 1024)
                if hashlib.sha256(data).hexdigest() == package["sha256"]:
                    break
            except OSError:
                continue
        else:
            raise RuntimeError("Unable to retrieve verified " + name)
    if hashlib.sha256(data).hexdigest() != package["sha256"]:
        raise ValueError("Unexpected release SHA-256")
    executable = "zenoh-bridge-" + kind + (".exe" if os.name == "nt" and not linux_arch else "")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        (member,) = [m for m in z.namelist() if Path(m).name == executable]
        binary = z.read(member)
    path = dest / executable
    if not path.exists() or path.read_bytes() != binary:
        with tempfile.NamedTemporaryFile(dir=dest, delete=False) as f:
            f.write(binary)
        os.chmod(f.name, 0o755)
        os.replace(f.name, path)
    if not linux_arch:
        subprocess.run([str(path), "--version"], check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kind", choices=["ros2dds", "dds"], default="dds")
    p.add_argument("--archive", type=Path)
    a = p.parse_args()
    install(a.kind, a.archive)
