"""Version a scene map only when an explicit rebuild would overwrite it."""
import hashlib
import json
import re
import tempfile
from pathlib import Path

FILES = ("room.yaml", "room.pgm", "survey.json")


def navigation_map(scene, frame):
    """Bind map coordinates to both the persisted occupancy files and the physical scene."""
    if not frame.get("map") or frame["phase"] in ("mapping", "error"):
        return None
    # Older indoor seed files used 'scene' for the SHA-256 of the arena MJCF.
    version = frame.get("sceneVersion") or frame.get("scene")
    digest = frame.get("id")
    if not all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in (version, digest)):
        return None
    if scene.get("version", version) != version:
        return None
    # room.yaml covers scale and origin. The scene hash also covers the mesh transform.
    key = f"map/{scene['id']}/{version}/{digest}"
    return hashlib.sha256(key.encode()).hexdigest()


def source(folder):
    if folder.resolve() != folder:
        raise ValueError("无效的地图目录")
    files = {}
    for name, limit in zip(FILES, (65536, 16*1024**2, 65536)):
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            raise ValueError("场景地图文件不完整")
        files[name] = path.read_bytes()
    survey = json.loads(files["survey.json"])
    if not isinstance(survey, dict) or survey.get("id") != hashlib.sha256(files["room.yaml"]+files["room.pgm"]).hexdigest():
        raise ValueError("地图正在更换，或版本与建图记录不符")
    return files, survey


def version(scene, survey):
    return navigation_map(scene, dict(map=True, phase="offline", id=survey.get("id"), scene=survey.get("scene")))


def preserve(folder: Path, scene):
    from resource_store import roots

    if not (folder/"survey.json").is_file():
        return
    files, survey = source(folder)
    digest = version({"id": scene["id"]}, survey)
    if not digest:
        raise ValueError("无法验证原场景地图版本")
    dest = roots()[0]/"scene-maps"/scene["id"]/digest
    if dest.exists():
        if version({"id": scene["id"]}, source(dest)[1]) != digest:
            raise ValueError("历史场景地图校验失败")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.parent.resolve() != dest.parent:
        raise ValueError("无效的地图历史目录")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"record"
        stage.mkdir()
        for name, raw in files.items():
            (stage/name).write_bytes(raw)
        (stage/"metadata.json").write_text(json.dumps(dict(
            name=scene["name"], created=int((folder/"survey.json").stat().st_mtime*1000)
        )), encoding="utf-8")
        stage.rename(dest)
