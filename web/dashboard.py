"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
from as2_shortcuts import KEYS, MAX_PCM
from as2_platform import SENSORS, recent_recordings
from as2_snapshots import body_snapshots
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Address
import json
import os
import time
from urllib.parse import parse_qs, urlsplit

from as2_camera import CAMERA_FRAME, CameraUnavailable
from as2_control import Control
from as2_demo import SimulatedSport, sample_cloud
from simulation.manager import Simulation
import robot_state
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from resource_store import write_frames, job_list, roots
from navigation import Handler as NavigationHandler, MissionRunner
from as2_page import CAMERA_PAGE, HTML, PAGE, POINTCLOUD_PAGE, POINTCLOUD_VIEWER
from dashboard_views import static_asset, page
from server import Handler, TOKEN


def sensor_json(path, *, body=None, timeout, limit=None):
    """Only contact the configured loopback sensor service, without proxies or redirects."""
    with closing(HTTPConnection(urlsplit(SENSORS).netloc, timeout=timeout)) as client:
        headers = {"Origin": SENSORS, "Content-Type": "application/json"} if body is not None else {}
        client.request("POST" if body is not None else "GET", path, body, headers)
        with client.getresponse() as response:
            if response.status != 200:
                raise HTTPException(response.status)
            return json.loads(response.read(limit))


class DashboardHandler:
    def do_GET(self):
        if not self.valid_host():
            return self.json(403, {})
        url = urlsplit(self.path)
        path = url.path
        if path in ("/walk", "/walk/"):
            return self.redirect(SENSORS + "/?replay=latest#map")
        if path == "/task-status":
            try:
                state = sensor_json("/task-status", timeout=.6, limit=4096)
            except (OSError, HTTPException, ValueError):
                state = {"capture": "unavailable"}
            return self.json(200, state)
        if path in ("/api/state", "/api/replay"):
            return NavigationHandler.navigation_get(self, self.server.navigation, path)
        if path == CAMERA_PAGE:
            return self.redirect("/real#live-camera")
        if path in {"/", "/simulation", "/lab", PAGE, "/real", POINTCLOUD_PAGE}:
            physics = parse_qs(url.query).get("mode") == ["mujoco"]
            return self.reply(200, HTML, page(path, self.server.default_ip, self.server.source,
                                              physics=physics))
        if path == "/api/archive":
            return self.json(200,dict(tasks=job_list(),path=str(roots()[0])))
        if path == "/api/overview":
            return self.json(200, dict(recordings=recent_recordings(), sensors=SENSORS))
        if path == "/api/overview/live":
            control = self.server.session.control
            return self.json(200, control.observation() if control else {"connected": False})
        if path == "/api/robot-state":
            params = parse_qs(url.query, keep_blank_values=True)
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
            camera = session.preview
            if not camera or not camera.conn.is_connected:
                return self.json(503, {"error": "请先在真机控制页连接 AS2"})
            try:
                self.page_headers = {**self.page_headers, "X-Camera-Source": "VideoStream"}
                return self.reply(200, "image/jpeg", camera.frame())
            except CameraUnavailable as error:
                return self.json(503, {"error": str(error)})
        if path == "/cloud":
            status = 304 if self.headers.get("If-None-Match") == '"demo"' else 200
            return self.reply(status, "application/octet-stream", self.server.sample, {
                "X-Cloud-Topic": "demo/stairs", "X-Cloud-Frame": "demo", "X-Cloud-Sequence": "1",
                "X-Cloud-State": "live", "ETag": '"demo"',
            })
        if path == "/favicon.ico":
            return self.reply(204, "image/x-icon", b"")
        self.json(404, {})

    def do_POST(self):
        if self.path == "/api/control":
            return NavigationHandler.navigation_post(self, self.server.navigation)
        if not self.valid_framing():
            return self.json(400, {"error": "无效请求"})
        # Closing with unread POST bytes can reset a loopback connection on Windows.
        if self.path.startswith(("/api/", "/live/")):
            try:
                limit = 2048 if self.path.startswith("/live/api/shortcut/") else 256
                if self.path == "/api/archive":
                    limit = 8 * 1024**2
                elif self.path == "/live/api/shortcut/PlayStream":
                    limit = MAX_PCM
                self.control_body(limit)
            except (TimeoutError, ValueError):
                return self.json(400, {"error": "无效控制请求"})
        if not self.valid_origin():
            return self.json(403, {"error": "仅允许本机控制台操作"})
        if self.path == "/api/archive":
            try:
                data = json.loads(self.control_body())
                if data.get("op") in ("cancel", "configure", "clear"):
                    result = sensor_json("/resources", body=json.dumps(data).encode(), timeout=4)
                else:
                    result = write_frames(data)
                return self.json(200, result)
            except (TypeError, KeyError, ValueError, OSError, AttributeError, HTTPException):
                return self.json(400, {"error": "无法保存仿真记录，请检查数据与存储空间"})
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
        permit = (lease, self.headers.get("X-AS2-Input-Epoch", "0"))
        path = self.path.removeprefix("/live")
        if path == "/status":
            if self.headers.get("X-AS2-Reset-Input") == "1":
                control.pause(permit)
            return self.json(200, control.snapshot(lease, background=self.headers.get("X-AS2-Background") == "1"))
        if path == "/pause":
            control.pause(permit)
            return self.json(200, {})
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
                if (not isinstance(options, dict) or set(options) - {"seat_only"}
                        or type(options.get("seat_only", False)) is not bool):
                    raise ValueError
            except ValueError:
                return self.json(400, {"error": "无效控制选项"})
            return self.json(*control.enable(seat_only=options.get("seat_only", False)))
        if not control.permitted(lease):
            return self.json(403, {"error": "真机控制已锁定"})
        if path == "/steer":
            try:
                data = json.loads(self.control_body())
                if (not isinstance(data, dict) or not isinstance(data.get("token"), str)
                        or not TOKEN.fullmatch(data["token"]) or type(data.get("revision")) is not int
                        or not isinstance(data.get("direction"), str)):
                    raise ValueError
            except ValueError:
                return self.json(400, {"error": "无效的换向请求"})
            return self.json(*control.steer(permit, data["token"], data["revision"], data["direction"]))
        if path == "/escape":
            try:
                payload = json.loads(self.control_body())
                if not isinstance(payload, dict) or any(type(payload.get(k)) is not int
                                                        for k in ("mode", "version")):
                    raise ValueError
            except ValueError:
                return self.json(400, {"error": "无效的姿态退出请求"})
            return self.json(*control.escape_pose(permit, payload["mode"], payload["version"]))
        if path.startswith("/api/shortcut/"):
            method = path.removeprefix("/api/shortcut/")
            if method not in KEYS:
                return self.json(404, {"error": "未知快捷键"})
            if self.headers.get("X-AS2-Confirm") != method:
                return self.json(403, {"error": "请确认本次快捷键操作"})
            try:
                if method == "PlayStream":
                    if self.headers.get_content_type() != "application/octet-stream":
                        raise ValueError
                    data = self.control_body()
                else:
                    data = json.loads(self.control_body())
            except ValueError:
                return self.json(400, {"error": "无效快捷键参数"})
            return self.json(*control.shortcut(method, data, permit))
        from as2_live import request_lease
        marker = request_lease.set(permit)
        try:
            if path == "/attitude":
                try:
                    levels = json.loads(self.control_body())
                except ValueError:
                    return self.json(400, {"error": "无效的姿态请求"})
                return self.json(*control.attitude(levels))
            self.dispatch_control(control, path)
        finally:
            request_lease.reset(marker)


class DashboardServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_close(self):
        if hasattr(self, "navigation"):
            self.navigation.shutdown()
        if hasattr(self, "simulation"):
            self.simulation.close()
        super().server_close()


def make_server(port, ip="", source=""):
    from as2_live import LiveSession
    from webrtc_server import WebRTCHandler

    class LiveHandler(DashboardHandler, WebRTCHandler, Handler):
        pass

    server = DashboardServer(("127.0.0.1", port), LiveHandler)
    server.simulation = Simulation()
    server.navigation = MissionRunner()
    server.default_ip, server.source = ip, source
    server.session = LiveSession()
    server.control = Control("demo", lambda _: SimulatedSport())
    server.sample = sample_cloud()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ip", type=IPv4Address)
    parser.add_argument("--source", type=IPv4Address)
    args = parser.parse_args()
    os.environ["NO_PROXY"] = "*"
    with make_server(args.port, str(args.ip or ""), str(args.source or "")) as server:
        server.session.use_bridge = True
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
