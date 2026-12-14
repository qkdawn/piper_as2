#!/usr/bin/env python3
"""Run AS2 controls or the read-only camera service on the onboard computer."""

import argparse
import re
import signal
from http.server import ThreadingHTTPServer
from local_http import LocalHTTP

from as2_camera import CAMERA_FRAME, CAMERA_PORT, Camera, CameraUnavailable
from as2_control import Control
from as2_page import ASSETS, HTML, PAGE, PAGE_HEADERS, WEB_DIR, render_page


PHASES = ("tap", "start", "renew", "stop")
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,80}")


class LocalHandler(LocalHTTP):
    page_headers = PAGE_HEADERS


class CameraHandler(LocalHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def do_GET(self):
        if not self.valid_host():
            self.json(403, {"error": "仅允许通过本机端口访问"})
        elif self.path != CAMERA_FRAME:
            self.json(404, {"error": "页面不存在"})
        else:
            try:
                frame = self.server.camera.frame()
            except CameraUnavailable as error:
                self.json(503, {"error": str(error)})
            else:
                self.reply(200, "image/jpeg", frame)


class Handler(LocalHandler):
    def do_GET(self):
        if not self.valid_host():
            self.json(403, {"error": "仅允许通过本机端口访问"})
        elif self.path == "/":
            return self.redirect(PAGE)
        elif self.path == "/api/status":
            self.json(*self.server.control.status())
        elif self.path == PAGE:
            self.reply(200, HTML, render_page(PAGE))
        elif self.path == "/favicon.ico":
            self.reply(204, "image/x-icon", b"")
        elif self.path in ASSETS:
            name, content_type = ASSETS[self.path]
            self.reply(200, content_type, (WEB_DIR / name).read_bytes())
        else:
            self.json(404, {"error": "页面不存在"})

    def do_POST(self):
        if not self.valid_origin():
            self.json(403, {"error": "控制请求必须来自机械狗页面"})
            return
        self.dispatch_control(self.server.control, self.path)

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
            body = self.json_body()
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
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        host = "127.0.0.1:{}".format(server.server_port)
        origin = "http://" + host
        if args.camera_only:
            server.camera = Camera(args.interface)
            print("AS2 front camera: " + origin + CAMERA_FRAME, flush=True)
        else:
            server.control = Control(args.interface)
            print("AS2 web control: " + origin + PAGE, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if not args.camera_only:
                server.control.close()


if __name__ == "__main__":
    main()
