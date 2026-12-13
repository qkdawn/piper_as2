"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
import gzip
from functools import lru_cache
from as2_platform import UI, SENSORS, navigation, recent_recordings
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
from lab.control import Lab
from navigation import Handler as NavigationHandler, NavigationLab
from as2_page import (ASSETS, CAMERA_PAGE, HTML, JAVASCRIPT, PAGE, POINTCLOUD_PAGE,
                      POINTCLOUD_VIEWER, WEB_DIR)
from server import Handler

VIEWER = WEB_DIR.parent / "script" / "pointcloud"
STATIC = {**ASSETS, "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
          "/live.js": ("live.js", JAVASCRIPT)}


STATIC.update({
    "/lab.js": ("lab/ui.js", JAVASCRIPT),
    "/nav/app.js": ("navigation/app.js", JAVASCRIPT),
    "/nav/world.js": ("navigation/world.js", JAVASCRIPT),
    "/nav/map.js": ("navigation/map.js", JAVASCRIPT),
    "/nav/style.css": ("navigation/style.css", "text/css; charset=utf-8"),
    "/episode.js": ("lab/episode.js", JAVASCRIPT),
    "/nav2.js": ("lab/nav2.js", JAVASCRIPT),
    "/lab.css": ("lab/style.css", "text/css; charset=utf-8"),
    "/physics.js": ("physics.js", JAVASCRIPT),
    "/physics.css": ("physics.css", "text/css; charset=utf-8"),
    "/platform.css": ("platform.css", "text/css; charset=utf-8"),
    "/overview.js": ("overview.js", JAVASCRIPT),
    "/style.css": ("sensors/ui/style.css", "text/css; charset=utf-8"),
    "/as2/rig.json": ("sensors/ui/as2/rig.json", "application/json"),
    "/as2/LICENSE": ("sensors/ui/as2/LICENSE", "text/plain"),
    "/twin.js": ("sensors/ui/twin.js", JAVASCRIPT),
    "/scene.js": ("sensors/ui/scene.js", JAVASCRIPT),
})
for module in ("three.module.min.js", "three.core.min.js"):
    STATIC["/" + module] = (WEB_DIR.parent / ".cache/sensors/assets/node_modules/three/build" / module, JAVASCRIPT)


@lru_cache(maxsize=1)
def model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


def page(path, default_ip, source, *, physics=False, offline=False):
    def load(name):
        return (WEB_DIR / name).read_text(encoding="utf-8-sig")

    path = "/simulation" if path == PAGE else path
    actions = ""
    kind = "controls-page"
    assets = ('<link rel="stylesheet" href="/assets/sidebar.css">'
              '<link rel="stylesheet" href="/assets/as2.css"><link rel="stylesheet" href="/dashboard.css">')
    if offline and path in ("/real", CAMERA_PAGE):
        title = "真机控制" if path == "/real" else "前置相机"
        content = '<section class="offline-note">当前服务仅运行离线实验，设备连接已关闭。</section>'
        actions = '<a class="primary-action" href="/lab">导航与遥操作 →</a>'
    elif path == "/":
        title, kind = "平台总览", "overview"
        content = load("overview.html").format(twin=load("twin-panel.html"),
                    data_url=SENSORS+("/?replay=latest" if offline else "/"),
                    data_label="去回放" if offline else "去采集")
        assets = '<link rel="stylesheet" href="/style.css"><script type="module" src="/overview.js"></script>'
        actions = f'<a class="primary-action" href="{SENSORS}/?replay=latest">本地回放 →</a>'
    elif path == "/lab":
        title, kind = "仿真导航", "navigation"
        assets = '<link rel="stylesheet" href="/nav/style.css"><script type="module" src="/lab.js"></script>'
        content = load("lab/index.html")
        actions = '<button id="power" class="subtle" hidden>结束仿真</button>'
    elif path == "/kinematic-test":
        title, kind = "导航与遥操作", "lab"
        assets = '<link rel="stylesheet" href="/lab.css"><script type="module" src="/kinematic.js"></script>'
        content = load("lab/kinematic.html")
        actions = '<a class="primary-action" href="/simulation?mode=mujoco">MuJoCo 仿真 →</a>'
    elif path == "/simulation" and physics:
        title, kind = "物理仿真", "physics"
        actions = '<a class="primary-action" href="/simulation">键盘演示</a>'
        assets = ('<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/physics.css">'
                  '<script type="module" src="/physics.js"></script>')
        content = load("physics.html").replace("{twin}", load("twin-panel.html"))
    elif path == POINTCLOUD_PAGE:
        title = "点云示例"
        content = f'<iframe class="pointcloud-viewer" src="{POINTCLOUD_VIEWER}" title="静态示例点云"></iframe>'
    elif path == CAMERA_PAGE:
        title = "前置相机"
        content = load("camera.html")
        assets += '<script defer src="/assets/as2-camera.js"></script>'
    else:
        live = path == "/real"
        title = "真机控制" if live else "模拟控制"
        content = load("control.html").replace("Python 动作控制", "动作控制")
        if live:
            content = load("live.html").format(ip=default_ip, source=source) + content.replace("即停 ", "停止移动 ")
            assets += '<script defer src="/live.js"></script>'
        else:
            actions = '<a class="primary-action" href="/simulation?mode=mujoco">MuJoCo 物理仿真 →</a>'
        assets += '<script defer src="/assets/as2.js"></script>'
    if offline:
        actions = '<span class="offline-flag">离线</span>' + actions
    return load("platform.html").format(title=title, kind=kind, nav=navigation(path, offline),
                                        actions=actions, assets=assets, content=content).encode()


class DashboardHandler:
    def do_GET(self):
        if not self.valid_host():
            return self.json(403, {})
        path = urlsplit(self.path).path
        if path in ("/api/state", "/api/replay"):
            return NavigationHandler.navigation_get(self, self.server.navigation, path)
        if self.server.kinematic_test:
            if path == "/kinematic.js":
                return self.reply(200, JAVASCRIPT, (WEB_DIR / "lab/kinematic.js").read_bytes())
            if path == "/kinematic-test":
                return self.reply(200, HTML, page("/kinematic-test", "", ""))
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
        if path == "/api/lab":
            return self.json(*self.server.lab.request())
        if path == "/api/lab/nav2":
            with self.server.lab.lock:
                state = self.server.lab.nav2.snapshot()
            return self.json(200, state)
        if path == "/api/lab/episode":
            with self.server.lab.lock:
                try:
                    episode = self.server.lab.episodes.latest()
                except (OSError, ValueError):
                    return self.json(404, {"error": "没有可读的演示记录"})
            return self.json(200, episode)
        if path == "/as2/model.bin":
            return self.reply(200, "application/octet-stream", model())
        if path in STATIC:
            name, mime = STATIC[path]
            file = WEB_DIR / name
            if not file.is_file():
                return self.json(404, {})
            return self.reply(200, mime, file.read_bytes())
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
        if path == POINTCLOUD_VIEWER:
            self.page_headers = {"Content-Security-Policy":
                                 "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"}
            return self.reply(200, HTML, (VIEWER / "index.html").read_bytes())
        if path == "/viewer.js":
            js = (VIEWER / "viewer.js").read_text(encoding="utf-8").replace("实时接收", "静态示例")
            return self.reply(200, JAVASCRIPT, js.encode())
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
        if self.path == "/api/lab":
            self.close_connection = True
            if not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
                return self.json(403, {"error": "仅允许本机操作"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                self.connection.settimeout(2)
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise ValueError
                result = self.server.lab.request(request)
            except (ValueError, RecursionError, TimeoutError):
                return self.json(400, {"error": "无效工作台请求"})
            except OSError:
                return self.json(500, {"error": "场景保存失败"})
            return self.json(*result)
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
            self.navigation.close()
        if hasattr(self, "lab"):
            self.lab.close()
        if hasattr(self, "simulation"):
            self.simulation.close()
        super().server_close()


def make_server(port, ip="", source="", *, offline=False, scene_file=None):
    if offline:
        handler, session = OfflineHandler, OfflineSession
    else:
        from as2_live import LiveSession
        from webrtc_server import WebRTCHandler

        class LiveHandler(DashboardHandler, WebRTCHandler, Handler):
            pass

        handler, session = LiveHandler, LiveSession
    lab = Lab(scene_file or WEB_DIR.parent / ".cache" / "lab" / "scenes.json")
    server = DashboardServer(("127.0.0.1", port), handler)
    server.simulation = Simulation()
    server.offline = offline
    server.lab = lab
    server.kinematic_test = scene_file is not None
    server.navigation = NavigationLab(WEB_DIR.parent / ".cache/navigation/session.json")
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
