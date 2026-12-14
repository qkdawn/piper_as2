#!/usr/bin/env python3
"""Run AS2 controls or the read-only camera service on the onboard computer."""

import argparse
import re
import signal

from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from local_http import LocalServer, json_body, result

from as2_camera import CAMERA_FRAME, CAMERA_PORT, Camera, CameraUnavailable
from as2_control import Control
from as2_page import ASSETS, PAGE, PAGE_HEADERS, workspace


PHASES = ("tap", "start", "renew", "stop")
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,80}")


def camera_frame(camera):
    try:
        return Response(camera.frame(), media_type="image/jpeg")
    except CameraUnavailable as exc:
        return JSONResponse({"error": str(exc)}, 503)


def dispatch_control(request, control, path):
    prefix, _, action = path.rpartition("/")
    if prefix == "/api/command" and (action in control.actions or action == "stop"):
        return result(control.command(action))
    if prefix == "/api/posture" and action in ("stand-up", "stand-down"):
        return result(control.command(action))
    if prefix != "/api/jog" or (action not in control.jogs and action != "stop"):
        return JSONResponse({"error": "未知动作指令"}, 404)
    try:
        body = json_body(request)
        phase, token = body["phase"], body["token"]
        if phase not in PHASES or not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise ValueError("phase or token")
        if action == "stop" and phase != "stop":
            raise ValueError("stop phase")
        if phase == "renew" and "profile" in body:
            raise ValueError("speed is fixed until release")
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"error": "无效的移动按键请求"}, 400)
    return result(control.jog(action, phase, token, body.get("profile", "fine")))


def make_control_server(port, *, camera_only=False):
    if camera_only:
        routes = [Route(CAMERA_FRAME, lambda req: camera_frame(req.app.state.server.camera))]
        return LocalServer(port, routes, headers=PAGE_HEADERS | {"Cross-Origin-Resource-Policy": "same-origin"})

    def command(request):
        return dispatch_control(request, request.app.state.server.control, request.url.path)

    return LocalServer(port, [
        Route("/", lambda _: RedirectResponse(PAGE, 302)),
        Route(PAGE, workspace),
        Route("/api/ui", lambda _: JSONResponse({"entry": "onboard", "dashboard": False})),
        Route("/favicon.ico", lambda _: Response(status_code=204, media_type="image/x-icon")),
        Route("/api/status", lambda req: result(req.app.state.server.control.status())),
        Route("/api/{group}/{action}", command, methods=["POST"]),
    ], files=ASSETS, headers=PAGE_HEADERS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True, help="Onboard DDS interface")
    parser.add_argument("--port", type=int)
    parser.add_argument("--camera-only", action="store_true", help="Only serve read-only front camera frames")
    args = parser.parse_args()
    def stop_server(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    default_port = CAMERA_PORT if args.camera_only else 8766
    port = args.port if args.port is not None else default_port
    with make_control_server(port, camera_only=args.camera_only) as server:
        if args.camera_only:
            server.camera = Camera(args.interface)
            server.serve("AS2 front camera:", CAMERA_FRAME)
        else:
            server.control = Control(args.interface)
            server.cleanup.callback(server.control.close)
            server.serve("AS2 web control:", PAGE)


if __name__ == "__main__":
    main()
