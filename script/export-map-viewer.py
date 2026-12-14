"""Package a local AS2 map and trajectory with the existing WebGL viewer."""
import argparse
import base64
import json
from pathlib import Path


def export(folder, dest):
    viewer = Path(__file__).parent / "pointcloud"
    html = (viewer / "index.html").read_text(encoding="utf-8")
    js = (viewer / "viewer.js").read_text(encoding="utf-8")
    clouds = [p for p in folder.iterdir() if p.suffix.lower() in (".ply", ".pcd")]
    if len(clouds) != 1:
        raise ValueError("请选择一份 PCD 或 PLY")
    cloud = clouds[0]
    payload = {cloud.suffix[1:].lower(): base64.b64encode(cloud.read_bytes()).decode("ascii")}
    trajectory = folder / "trajectory.json"
    if trajectory.is_file():
        payload["json"] = base64.b64encode(trajectory.read_bytes()).decode("ascii")
    three = viewer.parents[1] / ".cache/sensors/assets/node_modules/three"
    for name in ("PLYLoader.js", "PCDLoader.js", "three.core.min.js"):
        path = three / ("build" if name.startswith("three") else "examples/jsm/loaders") / name
        html = html.replace("/" + name, "data:text/javascript;base64," + base64.b64encode(path.read_bytes()).decode())
    # Embed the controls just like the two loaders. No network access from a file URL.
    orbit = (viewer.parents[1] / "web/sensors/ui/orbit.js").read_bytes()
    controls = (three / "examples/jsm/controls/OrbitControls.js").read_bytes()
    orbit = orbit.replace(b"'./three.module.min.js'", b"'three'").replace(b"'./OrbitControls.js'", b"'controls'")
    html = html.replace('"imports":{', '"imports":{"controls":"data:text/javascript;base64,' +
                        base64.b64encode(controls).decode() + '",')
    js = js.replace('"/orbit.js"', '"data:text/javascript;base64,' + base64.b64encode(orbit).decode() + '"')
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
