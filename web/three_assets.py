"""Serve the same offline Three.js modules in standalone and embedded views."""
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".cache/sensors/assets/node_modules/three"
MODULES = {
    "/three.module.min.js": "build/three.module.min.js",
    "/three.core.min.js": "build/three.core.min.js",
    "/orbit.js": Path(__file__).resolve().parent / "sensors/ui/orbit.js",
    "/PLYLoader.js": "examples/jsm/loaders/PLYLoader.js",
    "/PCDLoader.js": "examples/jsm/loaders/PCDLoader.js",
    "/OrbitControls.js": "examples/jsm/controls/OrbitControls.js",
}


@lru_cache(maxsize=len(MODULES))
def module(path):
    data = (ROOT / MODULES[path]).read_bytes()
    return data.replace(b"from 'three'", b"from './three.module.min.js'") if path.endswith(("Controls.js", "Loader.js")) else data
