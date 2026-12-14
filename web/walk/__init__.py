"""Read-only offline planner assets. Never accept a client-supplied file path."""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MAP = ROOT.parents[1] / ".cache/as2-nav-walk"
DIST = ROOT.parents[1] / "frontend/dist"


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
        ref = hashlib.sha256((folder/"map.ply").read_bytes()).hexdigest()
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


def asset(path):
    if path in ("/walk", "/walk/", "/walk/index.html"):
        return 200, "text/html; charset=utf-8", (DIST / "walk.html").read_bytes()
    if path == "/walk/data.json":
        try:
            return 200, "application/json", json.dumps(page_data(), allow_nan=False).encode()
        except (OSError, ValueError, KeyError, TypeError):
            return 422, "application/json", b"null"
    return 404, "text/plain", b"Not found"


def export(target, folder=MAP):
    """Embed only validated map data in the self-contained Vite artifact."""
    html = (DIST / "export/walk.html").read_bytes()
    data = json.dumps(page_data(folder), allow_nan=False).replace("<", "\\u003c").encode()
    slot = b'id="grid">null</script>'
    if html.count(slot) != 1:
        raise ValueError("Invalid walk export template")
    target.write_bytes(html.replace(slot, b'id="grid">' + data + b"</script>"))
