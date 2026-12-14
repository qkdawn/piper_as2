"""Read-only offline planner assets. Never accept a client-supplied file path."""
import hashlib
import json
from pathlib import Path

from as2_page import VUE
from file_digest import sha256

ROOT = Path(__file__).resolve().parent
MAP = ROOT.parents[1] / ".cache/as2-nav-walk"
JS = "text/javascript; charset=utf-8"
FILES = {
    "index.html": (ROOT / "index.html", "text/html; charset=utf-8"),
    "style.css": (ROOT / "style.css", "text/css"),
    "vue.js": (VUE["/vue.js"][0], JS),
}


def read_map(folder=MAP, *, max_cells=100000):
    grid = json.loads((folder / "grid.json").read_bytes())
    w, h, r = grid["width"], grid["height"], grid["resolution"]
    x, y = grid["origin"]
    raw = (folder / "map.pgm").read_bytes()
    yaml = (folder / "map.yaml").read_bytes()
    meta = dict(line.split(": ", 1) for line in yaml.decode().splitlines() if line)
    if (type(w) is not int or type(h) is not int or min(w, h) < 1 or w*h > max_cells
            or not .025 <= r <= .10 or float(meta["resolution"]) != r
            or [round(x, 4), round(y, 4), 0] != json.loads(meta["origin"])
            or meta["image"] != "map.pgm" or meta["mode"] != "trinary"
            or meta["negate"] != "0" or float(meta["occupied_thresh"]) != .65
            or float(meta["free_thresh"]) != .25):
        raise ValueError("Inconsistent walk map metadata")
    header = f"P5\n{w} {h}\n255\n".encode()
    pixels = raw[len(header):]
    counts = dict(occupied=pixels.count(0), unknown=pixels.count(127), free=pixels.count(254))
    if (not raw.startswith(header) or len(pixels) != w*h or sum(counts.values()) != w*h
            or grid["cells"] != counts):
        raise ValueError("Invalid walk PGM")
    return dict(width=w, height=h, resolution=r, origin=[x, y], cells=counts,
                version=hashlib.sha256(yaml + raw).hexdigest(),
                pixels=[v for row in reversed(range(h)) for v in pixels[row*w:(row+1)*w]])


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


def data():
    try:
        return 200, JS, ("window.walkMap=" + json.dumps(page_data(), allow_nan=False) + ";").encode()
    except (OSError, ValueError, KeyError, TypeError):
        return 422, JS, b""


def ui():
    return 200, JS, (ROOT.parents[1]/".cache/walk.js").read_bytes() + (ROOT/"ui.js").read_bytes()


def planner():
    lib = ROOT.parents[1] / ".cache/sensors/assets/node_modules/ngraph.path"
    if not (lib / "LICENSE").is_file():
        return 503, JS, b"// Run python script/setup-dds.py"
    license = b"/*\n" + (lib/"LICENSE").read_bytes() + b"\n*/\n"
    return 200, JS, license + (lib/"dist/ngraph.path.umd.js").read_bytes() + b"\n" + (ROOT/"planner.js").read_bytes()


SCRIPTS = {"data.js": data, "ui.js": ui, "planner.js": planner}


def asset(path):
    name = "index.html" if path in ("/walk", "/walk/") else path.removeprefix("/walk/")
    if name in FILES:
        file, mime = FILES[name]
        return 200, mime, file.read_bytes()
    return SCRIPTS[name]() if name in SCRIPTS else (404, "text/plain", b"Not found")


def routes(prefix=""):
    from starlette.responses import FileResponse, Response
    from starlette.routing import Route

    base = prefix + "/walk"
    index = FILES["index.html"]
    files = {base: index, base + "/": index, **{base + "/" + k: v for k, v in FILES.items()}}
    def static(request):
        file, mime = files[request.url.path]
        return FileResponse(file, media_type=mime)

    def script(request):
        status, mime, body = SCRIPTS[request.url.path.rsplit("/", 1)[1]]()
        return Response(body, status, media_type=mime)

    return [*(Route(path, static) for path in files), *(Route(base + "/" + k, script) for k in SCRIPTS)]


def export(target):
    html = (ROOT / "index.html").read_text(encoding="utf8")
    css = (ROOT / "style.css").read_text(encoding="utf8")
    html = html.replace('<link rel="stylesheet" href="/walk/style.css">', f"<style>{css}</style>")
    for name in ("vue.js", "planner.js", "data.js", "ui.js"):
        status, _, data = asset("/walk/" + name)
        if status != 200:
            raise ValueError("Map unavailable")
        html = html.replace(f'<script src="/walk/{name}"></script>',
                            "<script>" + data.decode() + "</script>")
    target.write_text(html, encoding="utf8")
