"""Verify pinned Unitree sources before passing any files to MuJoCo."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / ".cache/sensors/as2_model"
MANIFEST = json.loads(Path(__file__).with_name("as2-model.json").read_text())
REV = MANIFEST["revision"]
BASE = f"https://raw.githubusercontent.com/unitreerobotics/unitree_ros/{REV}/"


def url(name):
    prefix = "" if name == "LICENSE" else "robots/as2_description/"
    if name.endswith(".STL"):
        prefix += "meshes/"
    elif name.endswith(".urdf"):
        prefix += "urdf/"
    return BASE + prefix + name


def verify(folder=CACHE):
    bad = []
    for name, digest in MANIFEST["sha256"].items():
        path = folder / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            bad.append(name)
    if bad:
        raise ValueError("模型缺失或 SHA-256 不符：" + ", ".join(bad) +
                         "。请运行 python script/setup-as2-sim.py --fetch")


def fetch(folder=CACHE):
    from tempfile import TemporaryDirectory
    from urllib.request import urlopen

    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as stage:
        for name, digest in MANIFEST["sha256"].items():
            file = folder / name
            if file.exists():
                if hashlib.sha256(file.read_bytes()).hexdigest() == digest:
                    continue
                raise ValueError(f"{name} 校验失败，请先备份并移出冲突文件")
            with urlopen(url(name), timeout=45) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"下载校验失败：{name}")
            (Path(stage) / name).write_bytes(data)
        for file in Path(stage).iterdir():
            file.rename(folder / file.name)
    verify(folder)
