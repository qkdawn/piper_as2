"""Read-only offline planner assets. Never accept a client-supplied file path."""
import hashlib
import json
from pathlib import Path

from file_digest import sha256
from runtime_config import DIST


ROOT = Path(__file__).resolve().parent
MAP = ROOT.parents[1] / ".cache/as2-nav-walk"


def _grid_source(folder, *, scene=False):
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError

    files = [folder/"room.yaml", folder/"room.pgm"] if scene else list(folder.iterdir())
    configs = [p for p in files if p.suffix.lower() in (".yaml", ".yml")]
    images = [p for p in files if p.suffix.lower() in (".pgm", ".png")]
    if len(configs) != 1 or configs[0].is_symlink() or configs[0].stat().st_size > 4 * 1024**2:
        raise ValueError("需要一份有效的本地地图 YAML")
    yaml = configs[0]
    raw = yaml.read_bytes()
    try:
        meta = YAML(typ="safe").load(raw)
    except YAMLError as exc:
        raise ValueError("无法解析地图 YAML") from exc
    if not isinstance(meta, dict):
        raise ValueError("缺少地图参数")
    if "image" in meta:
        images = [p for p in images if meta["image"] in (p.name, "./" + p.name)]
    if len(images) != 1 or images[0].is_symlink() or not images[0].is_file():
        raise ValueError("地图图片必须是同目录下的 PGM 或 PNG")
    return yaml, images[0], raw, meta


def grid_sources(folder):
    return _grid_source(folder)[:2]


def read_map(folder=MAP, *, max_cells=None, preview=False, scene=False, include_pixels=True):
    import math
    from PIL import Image

    _, image, raw, meta = _grid_source(folder, scene=scene)
    try:
        res = float(meta["resolution"])
        x, y, yaw = map(float, meta["origin"])
        low, high = float(meta.get("free_thresh", .25)), float(meta.get("occupied_thresh", .65))
        negate = meta.get("negate", 0)
        mode = meta.get("mode", "trinary").lower()
        if (mode not in ("trinary", "scale", "raw") or negate not in (0, 1)
                or not 0 <= low < high <= 1 or res <= 0
                or not all(map(math.isfinite, (res, x, y, yaw)))):
            raise ValueError("地图图片、阈值或坐标参数无效")
        if not preview and (yaw or mode != "trinary"):
            raise ValueError("当前离线路径规划仅支持无旋转的三值栅格")
        # Original simulated SLAM files encode unknown as 205 (occupancy ~0.19608).
        # Match the Nav2 runtime fix while keeping their byte-level version stable.
        if (scene and meta.get("image") == "room.pgm" and meta.get("mode") == "trinary"
                and meta.get("negate") == 0 and meta.get("free_thresh") == .25):
            low = .196
        with Image.open(image, formats=("PPM", "PNG")) as source:
            w, h = source.size
            if w*h > (max_cells or 16 * 1024**2):
                raise ValueError("地图超过当前栅格处理内存预算")
            def shade(v):
                if mode == "raw":
                    return 254 if v == 0 else 0 if v == 100 else 127
                p = (v if negate else 255-v) / 255
                return 0 if p >= high else 254 if p <= low else 127
            pixels = source.convert("L").point([shade(i) for i in range(256)])
            if "A" in source.getbands() or "transparency" in source.info:
                alpha = source.convert("RGBA").getchannel("A")
                pixels.paste(127, mask=alpha.point([255]*255+[0]))
            data = pixels.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    except (KeyError, AttributeError, TypeError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法解析地图图片或 YAML") from exc
    digest = hashlib.sha256(raw)
    with image.open("rb") as stream:
        version = sha256(stream, digest)
    result = dict(width=w, height=h, resolution=res, origin=[x, y], yaw=yaw, mode=mode, version=version,
                  cells=dict(occupied=data.count(0), unknown=data.count(127), free=data.count(254)))
    if include_pixels:
        result["pixels"] = list(data)
    return result


def page_data(folder=MAP):
    grid = read_map(folder)
    try:
        report = json.loads((folder/"relocalization.json").read_bytes())
        with (folder / "map.ply").open("rb") as stream:
            ref = sha256(stream)
        if (report["grid"] != grid["version"] or report["reference"] != ref
                or not report["offline_only"] or len(report["matches"]) < 9):
            return grid
        summary = {key: float(report[key]) for key in ("yaw", "radius", "rmse")}
        for key in ("xy", "prior"):
            x, y = report[key]
            summary[key] = [float(x), float(y)]
        summary["count"] = len(report["matches"])
        json.dumps(summary, allow_nan=False)
        grid["replay"] = summary
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return grid


def data(request):
    from starlette.responses import JSONResponse

    try:
        return JSONResponse(page_data())
    except (OSError, ValueError, KeyError, TypeError):
        return JSONResponse(None, 422)


def routes(prefix=""):
    from starlette.responses import FileResponse
    from starlette.routing import Route

    def page(request):
        return FileResponse(DIST / "walk.html", media_type="text/html")

    base = prefix + "/walk"
    return [*(Route(base + suffix, page) for suffix in ("", "/", "/index.html")), Route(base + "/data.json", data)]


def export(target, folder=MAP):
    """Embed only validated map data in the self-contained Vite artifact."""
    html = (DIST / "export/walk.html").read_bytes()
    data = json.dumps(page_data(folder), allow_nan=False).replace("<", "\\u003c").encode()
    slot = b'id="grid">null</script>'
    if html.count(slot) != 1:
        raise ValueError("Invalid walk export template")
    target.write_bytes(html.replace(slot, b'id="grid">' + data + b"</script>"))
