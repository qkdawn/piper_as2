"""Quest-only loopback listener. The driving tab retains the AS2 session."""
import json
from threading import Lock
from time import monotonic
from uuid import UUID

import anyio
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Route

from communication.http.local_http import CONNECTION_HEADERS, LocalServer
from runtime.config.runtime_config import ROOT

PAGE = ROOT / "frontend/quest"
THREE = ROOT / "dependencies/node/node_modules/three/build"
RENDERERS = ROOT / "frontend/shared/renderers"
MODEL = ROOT / "workstation/assets/as2"
FILES = {
    "/cloud.js": (PAGE / "cloud.js", "text/javascript"),
    "/surround.js": (PAGE / "surround.js", "text/javascript"),
    "/chase.js": (PAGE / "chase.js", "text/javascript"),
    **{"/" + name: (RENDERERS / name, "text/javascript")
       for name in ("rig.js", "voxelLayer.js", "sceneVoxels.js", "potree.js")},
    "/Pass.js": (THREE.parent / "examples/jsm/postprocessing/Pass.js", "text/javascript"),
    "/Potree-LICENSE.txt": (ROOT / "frontend/entries/public/Potree-LICENSE.txt", "text/plain"),
    "/as2/rig.json": (MODEL / "rig.json", "application/json"),
    "/as2/model.bin.gz": (MODEL / "model.bin.gz", "application/gzip"),
    "/as2/LICENSE": (MODEL / "LICENSE", "text/plain"),
    "/": (PAGE / "index.html", "text/html"),
    "/icon.svg": (PAGE / "icon.svg", "image/svg+xml"),
    "/vr.css": (PAGE / "vr.css", "text/css"),
    "/vr.js": (PAGE / "vr.js", "text/javascript"),
    "/vr-peer.js": (PAGE / "vr-peer.js", "text/javascript"),
    **{"/" + name: (THREE / name, "text/javascript")
       for name in ("three.module.min.js", "three.core.min.js")},
}
HEADERS = {
    **CONNECTION_HEADERS,
    # Only the fixed local module aliases in index.html may run inline.
    "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:; "
                               "script-src 'self' 'sha256-vv8kb/i78XknMARrj1CpwzWelTka8so7G/4bXeEGVls='; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


async def pair(request):
    server = request.app.state.server
    desktop = not isinstance(server, Quest)
    quest = server.quest if desktop else server
    if quest is None:
        raise HTTPException(503, "请使用 -VR 启动工作台")
    try:
        if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            raise ValueError()
        message = json.loads(request.state.body)
        if message != {}:
            if not isinstance(message, dict) or set(message) != {"id", "sdp"}:
                raise ValueError()
            if not isinstance(message["id"], str) or str(UUID(message["id"])) != message["id"]:
                raise ValueError()
            if not isinstance(message["sdp"], str) or not message["sdp"].encode("utf-8").startswith(b"v=0"):
                raise ValueError()
        return JSONResponse(quest.exchange(desktop, message))
    except (ValueError, RecursionError):
        raise HTTPException(400, "配对信息无效或已过期") from None


class Quest(LocalServer):
    def __init__(self, port):
        self.lock = Lock()
        self.offer = self.answer = None
        self.until = 0
        super().__init__(port, [Route("/pair", pair, methods=["POST"])],
                         files=FILES, headers=HEADERS, ready_route=False)

    def exchange(self, desktop, message):
        # At most one outstanding offer. A new desktop attempt invalidates both
        # halves of the previous exchange, even when the old headset wakes up.
        with self.lock:
            now = monotonic()
            if now >= self.until:
                self.offer = self.answer = None
            if not message:
                return (self.answer if desktop else self.offer) or {}
            if desktop:
                self.offer, self.answer, self.until = message, None, now + 30
            elif self.offer and self.offer["id"] == message["id"]:
                self.answer, self.offer = message, None
            else:
                raise ValueError()
            return {}

    async def run(self):
        # Uvicorn installs signal handlers on the main thread. Leave that to
        # the dashboard and shut this listener down with its lifespan.
        await anyio.to_thread.run_sync(self.runner.run, [self.socket])
        if not self.runner.started:
            raise RuntimeError("Quest listener failed to start")
