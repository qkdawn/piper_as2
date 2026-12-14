"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
from as2_platform import SENSORS, recent_recordings
from as2_snapshots import body_snapshots
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Address
import json
import os
import threading
import time
from urllib.parse import parse_qs, urlsplit

from as2_camera import CAMERA_FRAME, CameraUnavailable
from as2_control import Control
from as2_demo import SimulatedSport, sample_cloud
from simulation.manager import Simulation
import robot_state
from navigation import Handler as NavigationHandler, MissionRunner
from as2_page import CAMERA_PAGE, HTML, PAGE, POINTCLOUD_PAGE, POINTCLOUD_VIEWER
from dashboard_views import static_asset, page
from server import Handler

class DashboardHandler:
    def do_GET(self):
        if not self.valid_host():
            return self.json(403, {})
        path = urlsplit(self.path).path
        if path == "/walk" or path.startswith("/walk/"):
            from walk import asset
            return self.reply(*asset(path))
        if path in ("/api/state", "/api/replay"):
            return NavigationHandler.navigation_get(self, self.server.navigation, path)
        if path in {"/", "/simulation", "/lab", PAGE, "/real", POINTCLOUD_PAGE, CAMERA_PAGE}:
            physics = parse_qs(urlsplit(self.path).query).get("mode") == ["mujoco"]
            return self.reply(200, HTML, page(path, self.server.default_ip, self.server.source,
                                              physics=physics, offline=self.server.offline))
        if path == "/api/overview":
            return self.json(200, dict(snapshots=body_snapshots(), recordings=recent_recordings(),
                                       sensors=SENSORS))
        if path == "/api/robot-state":
            params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
            return self.json(*robot_state.read(self.server, params, body_snapshots))
        if path == "/api/simulation":
            return self.json(*self.server.simulation.request("state"))
        static = static_asset(path)
        if static is not None:
            if path == POINTCLOUD_VIEWER:
                self.page_headers = {"Content-Security-Policy":
                                     "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"}
            return self.reply(200, *static)
        if path == "/api/status":
            return self.json(*self.server.control.status())
        if path == CAMERA_FRAME:
            session = self.server.session
            camera = session.camera
            if not camera or not session.conn or not session.conn.is_connected:
                return self.json(503, {"error": "请先在真机控制页连接 AS2"})
            try:
                return self.reply(200, "image/jpeg", camera.frame())
            except CameraUnavailable as error:
                return self.json(503, {"error": str(error)})
        if path == "/cloud":
            self.send_response(304 if self.headers.get("If-None-Match") == '"demo"' else 200)
            self.send_header("X-Cloud-Topic", "demo/stairs")
            self.send_header("X-Cloud-Frame", "demo")
            self.send_header("X-Cloud-Sequence", "1")
            self.send_header("X-Cloud-State", "live")
            self.send_header("ETag", '"demo"')
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(self.server.sample)))
            self.end_headers()
            if self.headers.get("If-None-Match") != '"demo"':
                self.wfile.write(self.server.sample)
            return
        if path == "/favicon.ico":
            return self.reply(204, "image/x-icon", b"")
        self.json(404, {})

    def do_POST(self):
        if self.path == "/api/control":
            return NavigationHandler.navigation_post(self, self.server.navigation)
        if self.server.offline and not self.path.startswith("/api/"):
            self.close_connection = True
            return self.json(403, {"error": "离线演示未启用真机连接"})
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            return self.json(400, {"error": "无效请求"})
        # Closing with unread POST bytes can reset a loopback connection on Windows.
        if self.path.startswith(("/api/", "/live/")):
            try:
                self.control_body()
            except (TimeoutError, ValueError):
                return self.json(400, {"error": "无效控制请求"})
        if not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.json(403, {"error": "仅允许本机控制台操作"})
        if self.path == "/api/simulation":
            try:
                payload = json.loads(self.control_body())
                if not isinstance(payload, dict) or not isinstance(payload.get("op"), str):
                    raise ValueError
            except ValueError:
                return self.json(400, {"error": "无效仿真请求"})
            return self.json(*self.server.simulation.request(payload["op"], payload.get("instance")))
        if self.path.startswith("/api/"):
            return self.dispatch_control(self.server.control, self.path)
        if not self.path.startswith("/live/"):
            return super().do_POST()

        control = self.server.session.control
        if not control:
            if self.path == "/live/status":
                return self.json(200, {"connected": False})
            return self.json(409, {"error": "请先连接 AS2"})
        lease = self.headers.get("X-AS2-Lease", "")
        path = self.path.removeprefix("/live")
        if path == "/status":
            return self.json(200, control.snapshot(lease))
        if path == "/disable":
            control.disable(lease)
            return self.json(200, {"armed": False})
        if path == "/api/command/stop":
            return self.json(*control.command("stop"))
        try:
            age = time.time() * 1000 - int(self.headers.get("X-AS2-Time", "0"))
        except (ValueError, OverflowError):
            age = float("inf")
        if not -100 <= age <= 650:
            return self.json(409, {"error": "指令已过期，请重试"})
        if path == "/enable":
            try:
                options = json.loads(self.control_body() or b"{}")
                if not isinstance(options, dict) or type(options.get("position", False)) is not bool:
                    raise ValueError
            except ValueError:
                return self.json(400, {"error": "无效控制选项"})
            return self.json(*control.enable(allow_position=options.get("position", False)))
        if not control.permitted(lease):
            return self.json(403, {"error": "真机控制已锁定"})
        from as2_live import request_lease
        marker = request_lease.set(lease)
        try:
            self.dispatch_control(control, path)
        finally:
            request_lease.reset(marker)


class OfflineHandler(DashboardHandler, Handler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()


class OfflineSession:
    conn = camera = control = None

    def __init__(self):
        self.lock = threading.Lock()

    def close(self):
        return None


class DashboardServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_close(self):
        if hasattr(self, "navigation"):
            self.navigation.shutdown()
        if hasattr(self, "simulation"):
            self.simulation.close()
        super().server_close()


def make_server(port, ip="", source="", *, offline=False):
    if offline:
        handler, session = OfflineHandler, OfflineSession
    else:
        from as2_live import LiveSession
        from webrtc_server import WebRTCHandler

        class LiveHandler(DashboardHandler, WebRTCHandler, Handler):
            pass

        handler, session = LiveHandler, LiveSession
    server = DashboardServer(("127.0.0.1", port), handler)
    server.simulation = Simulation()
    server.offline = offline
    server.navigation = MissionRunner()
    server.allowed_hosts = {f"{host}:{server.server_port}" for host in ("localhost", "127.0.0.1")}
    server.default_ip, server.source = ip, source
    server.session = session()
    server.control = Control("demo", lambda _: SimulatedSport())
    server.sample = sample_cloud()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ip", type=IPv4Address)
    parser.add_argument("--source", type=IPv4Address)
    parser.add_argument("--offline", action="store_true", help="block live connection and control requests")
    args = parser.parse_args()
    os.environ["NO_PROXY"] = "*"
    with make_server(args.port, str(args.ip or ""), str(args.source or ""), offline=args.offline) as server:
        print(f"AS2 dashboard http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.control.close()
            with server.session.lock:
                server.session.close()


if __name__ == "__main__":
    main()
