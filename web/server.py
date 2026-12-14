#!/usr/bin/env python3
"""Run AS2 controls or the read-only camera service on the onboard computer."""

import argparse
import json
import re
import signal
from http.server import BaseHTTPRequestHandler
from local_http import LocalHandler, LocalServer

from as2_camera import CAMERA_FRAME, CAMERA_PORT, Camera
from as2_control import Control
from as2_page import ASSETS, HTML, PAGE, render_page


PHASES = ("tap", "start", "renew", "stop")
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,80}")


class CameraHandler(LocalHandler):
    response_headers = {"Cross-Origin-Resource-Policy": "same-origin"}
    forbidden = {"error": "仅允许通过本机端口访问"}
    missing = {"error": "页面不存在"}

    def get(self, path):
        if path == CAMERA_FRAME:
            return self.camera_frame(self.server.camera)
        return super().get(path)


class ControlHandler(LocalHandler):
    reads = {"/api/status": lambda req: req.server.control.status()}

    def dispatch_control(self, control, path):
        prefix, _, action = path.rpartition("/")
        if prefix == "/api/command" and (action in control.actions or action == "stop"):
            self.json(*control.command(action))
        elif prefix == "/api/posture" and action in ("stand-up", "stand-down"):
            self.json(*control.command(action))
        elif prefix == "/api/jog" and (action in control.jogs or action == "stop"):
            self.jog(control, action)
        else:
            self.json(404, {"error": "未知动作指令"})

    def jog(self, control, action):
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("type")
            body = json.loads(self.control_body())
            phase = body["phase"]
            token = body["token"]
            if phase not in PHASES or not isinstance(token, str) or not TOKEN.fullmatch(token):
                raise ValueError("phase or token")
            if action == "stop" and phase != "stop":
                raise ValueError("stop phase")
            if phase == "renew" and "profile" in body:
                raise ValueError("speed is fixed until release")
        except (ValueError, KeyError, TypeError, TimeoutError):
            self.json(400, {"error": "无效的移动按键请求"})
            return
        self.json(*control.jog(action, phase, token, body.get("profile", "fine")))


class Handler(ControlHandler):
    files = ASSETS
    forbidden = CameraHandler.forbidden
    missing = CameraHandler.missing
    log_message = BaseHTTPRequestHandler.log_message

    def get(self, path):
        if path == "/":
            return self.redirect(PAGE)
        if path == PAGE:
            return self.reply(200, render_page(PAGE), HTML)
        if path == "/favicon.ico":
            return self.reply(204, b"", "image/x-icon")
        return super().get(path)

    def do_POST(self):
        if not self.same_origin():
            return self.json(403, {"error": "控制请求必须来自机械狗页面"})
        try:
            self.control_body()
        except (TimeoutError, ValueError):
            return self.json(400, {"error": "无效控制请求"})
        self.dispatch_control(self.server.control, self.path)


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
    handler = CameraHandler if args.camera_only else Handler
    with LocalServer(port, handler) as server:
        if args.camera_only:
            server.camera = Camera(args.interface)
            server.serve("AS2 front camera:", CAMERA_FRAME)
        else:
            server.control = Control(args.interface)
            server.cleanup.callback(server.control.close)
            server.serve("AS2 web control:", PAGE)


if __name__ == "__main__":
    main()
