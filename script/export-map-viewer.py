"""Package a local AS2 map and trajectory with the existing WebGL viewer."""
import argparse
import base64
import json
from pathlib import Path


def export(folder, dest):
    viewer = Path(__file__).parent / "pointcloud"
    html = (viewer / "index.html").read_text(encoding="utf-8")
    js = (viewer / "viewer.js").read_text(encoding="utf-8")
    payload = {}
    for key, name, limit in (("ply", "map.ply", 64), ("json", "trajectory.json", 16)):
        path = folder / name
        if path.stat().st_size > limit * 1024**2:
            raise ValueError("file exceeds preview limit")
        payload[key] = base64.b64encode(path.read_bytes()).decode("ascii")
    script = "<script>window.embeddedMap=" + json.dumps(payload) + ";</script><script>" + js + "</script>"
    html = html.replace('<script src="/viewer.js" defer></script>', script)
    with dest.open("x", encoding="utf-8") as output:
        output.write(html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.folder, args.output)
