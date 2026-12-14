"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
from html import escape
from as2_shortcuts import KEYS
from as2_platform import NAV_FILES, SENSORS, SENSOR_FILES, sensor_page, pcd_loader, WORKSPACE, assets, model, navigation, recent_recordings
from as2_snapshots import body_snapshots
from ipaddress import IPv4Address
import json
import os
import time
from urllib.parse import parse_qs

from as2_control import DRIVE_SPEEDS, POSE_PROFILES, Control
from as2_demo import SimulatedSport, sample_cloud
from simulation.manager import Simulation
import robot_state
from local_http import CONNECTION_HEADERS
from navigation import Console, NAVIGATION_READS, navigation_post
from as2_page import (control_page, ASSETS, CAMERA_PAGE, HTML, JAVASCRIPT, PAGE, POINTCLOUD_PAGE,
                      POINTCLOUD_VIEWER, WEB_DIR)
from server import ControlHandler, TOKEN

VIEWER = WEB_DIR.parent / "script" / "pointcloud"
STATIC = {
    **ASSETS, **WORKSPACE,
    **{SENSORS + path: file for path, file in SENSOR_FILES.items()},
    "/as2/rig.json": (WORKSPACE["/as2/rig.json"][0], "application/json"),
    **assets(WEB_DIR, "dashboard.css rtc.js live.js shortcuts.js drive.css drive.js drive-twin.js "
                      "drive-sticks.js physics.js physics.css overview.js"),
    **assets(WEB_DIR / "navigation", NAV_FILES, "/nav/"),
    "/lab.js": ("lab/ui.js", JAVASCRIPT),
}


def page(path, default_ip, source, *, physics=False):
    def load(name):
        return (WEB_DIR / name).read_text(encoding="utf-8-sig")

    path = "/simulation" if path == PAGE else path
    actions = ""
    kind = "controls-page"
    assets = ('<link rel="stylesheet" href="/assets/sidebar.css">'
              '<link rel="stylesheet" href="/assets/as2.css"><link rel="stylesheet" href="/dashboard.css">')
    if path == "/":
        title, kind = "工作台", "overview"
        content = load("overview.html").format(twin=load("twin-panel.html"),
                    data_url=SENSORS + "/?replay=latest#library", data_label="查看全部")
        assets = '<link rel="stylesheet" href="/style.css"><script type="module" src="/overview.js"></script>'

    elif path == "/lab" or (path == "/simulation" and not physics):
        path = "/simulation"
        title, kind = "仿真实验", "navigation"
        assets = '<link rel="stylesheet" href="/nav/style.css"><script type="module" src="/lab.js"></script>'
        content = load("lab/index.html")
        actions = '<button id="power" class="subtle" hidden>结束仿真</button>'
    elif path == "/simulation" and physics:
        title, kind = "物理仿真", "physics"
        actions = '<a class="primary-action" href="/simulation">返回仿真实验</a>'
        assets = ('<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/physics.css">'
                  '<script type="module" src="/physics.js"></script>')
        content = load("physics.html").replace("{twin}", load("twin-panel.html"))
    elif path == POINTCLOUD_PAGE:
        title = "点云示例"
        actions = '<a class="primary-action" href="/simulation">返回仿真实验</a>'
        content = f'<iframe class="pointcloud-viewer" src="{POINTCLOUD_VIEWER}" title="静态示例点云"></iframe>'
    elif path == "/real":
        title, kind = "真机控制", "driving"
        content = control_page(ip=escape(default_ip), source=escape(source),
                               speeds=escape(json.dumps(DRIVE_SPEEDS)), poses=escape(json.dumps(POSE_PROFILES)),
                               bindings=escape(json.dumps(KEYS, ensure_ascii=False)))
        assets = ('<link rel="stylesheet" href="/drive.css">'
                  '<script defer src="/rtc.js"></script><script defer src="/live.js"></script><script defer src="/shortcuts.js"></script>'
                  '<script defer src="/drive-sticks.js"></script><script defer src="/drive.js"></script>')
        assets += '<script defer src="/assets/as2.js"></script>'
    else:
        raise ValueError(f"Unknown dashboard page: {path}")
    return load("platform.html").format(title=title, kind=kind, nav=navigation(path),
                                        actions=actions, assets=assets, content=content).encode()


def live_observation(control):
    return control.observation() if control else {"connected": False}


class InvalidPayload(ValueError):
    pass


class DashboardHandler(ControlHandler):
    response_headers = CONNECTION_HEADERS
    files = STATIC
    parse_query = True
    reads = ControlHandler.reads | NAVIGATION_READS | {
        "/api/overview": lambda req: (200, dict(recordings=recent_recordings(), sensors=SENSORS)),
        "/api/overview/live": lambda req: (200, live_observation(req.server.session.control)),
        "/api/robot-state": lambda req: robot_state.read(
            req.server, parse_qs(req.url.query, keep_blank_values=True), body_snapshots),
        "/api/simulation": lambda req: req.server.simulation.request("state"),
    }

    def payload(self, error, **fields):
        try:
            data = json.loads(self.control_body())
        except ValueError:
            raise InvalidPayload(error) from None
        if fields and (not isinstance(data, dict) or any(type(data.get(k)) is not t for k, t in fields.items())):
            raise InvalidPayload(error)
        return data

    def get(self, path):
        if path == "/real" and self.headers.get("Sec-Fetch-Dest") == "document":
            shell = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                     '<link rel="stylesheet" href="/dashboard.css"><script defer src="/rtc.js"></script>'
                     '<iframe data-workbench title="AS2"></iframe>')
            return self.reply(200, shell.encode(), HTML)
        if self.headers.get("Sec-Fetch-Dest") == "iframe":
            self.page_headers = {k:v.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
                                 for k,v in self.page_headers.items()}
        if path == "/rtc":
            from browser_rtc import handle
            return handle(self)
        if path == SENSORS + "/PCDLoader.js":
            return self.reply(200, pcd_loader(), JAVASCRIPT)
        if path == SENSORS:
            return self.redirect(SENSORS + "/")
        if path == SENSORS + "/":
            self.page_headers = {**self.page_headers, "Content-Security-Policy":
                "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"}
            replay = bool(parse_qs(self.url.query).get("replay"))
            return self.reply(200, sensor_page(replay, standalone=False), HTML)
        if path.startswith(SENSORS + "/walk/"):
            from walk import asset
            status, kind, body = asset(path[len(SENSORS):])
            return self.reply(status, body, kind)
        if path.startswith(SENSORS + "/"):
            return self.sensor_request(path[len(SENSORS):])
        if path in ("/walk", "/walk/", CAMERA_PAGE):
            target = "/real#live-camera" if path == CAMERA_PAGE else SENSORS + "/?replay=latest#map"
            return self.redirect(target)
        if path in {"/", "/simulation", "/lab", PAGE, "/real", POINTCLOUD_PAGE}:
            physics = parse_qs(self.url.query).get("mode") == ["mujoco"]
            content = page(path, self.server.default_ip, self.server.source, physics=physics)
            return self.reply(200, content, HTML)
        if path == "/as2/model.bin":
            return self.reply(200, model(), "application/octet-stream")
        if path == POINTCLOUD_VIEWER:
            self.page_headers = {"Content-Security-Policy":
                                 "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"}
            return self.reply(200, (VIEWER / "index.html").read_bytes(), HTML)
        if path == "/viewer.js":
            js = (VIEWER / "viewer.js").read_text(encoding="utf-8").replace("实时接收", "静态示例")
            return self.reply(200, js.encode(), JAVASCRIPT)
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
            return self.reply(204, b"", "image/x-icon")
        self.json(404, {})

    def sensor_request(self, route):
        # Only the data endpoints cross into the isolated DDS Python environment.
        from http.client import HTTPConnection, HTTPException
        reads = {"/state", "/cloud", "/replay", "/replay-cloud", "/library",
                 "/library/preview", "/maps/list", "/maps/status", "/maps/grid", "/maps/cloud", "/maps/export"}
        writes = {"/rtc", "/start", "/stop", "/select", "/record", "/finish", "/maps/action"}
        if route not in (reads if self.command == "GET" else writes):
            return self.not_found()
        port = self.server.sensor_port
        conn = HTTPConnection("127.0.0.1", port, timeout=15)
        try:
            body = None
            if self.command == "POST":
                try:
                    data = self.json_body(524288 if route == "/rtc" else 1024)
                    if route == "/rtc":
                        peer = self.server.session.conn
                        if not isinstance(data, dict) or not peer or not peer.is_connected:
                            return self.json(409, {"error": "浏览器未连接"})
                        data.update(robot=peer.ip, local=peer.source)
                    body = json.dumps(data).encode()
                except ValueError:
                    return self.json(400, {"error": "无效采集请求"})
            conn.request(self.command, self.path[len(SENSORS):], body,
                         {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"})
            res = conn.getresponse()
            headers = {k:res.getheader(k) for k in ("X-Topic","X-Sequence","X-Columns","X-Valid-Points",
                                           "Content-Disposition") if res.getheader(k)}
            return self.reply(res.status, res.read(), res.getheader("Content-Type"), headers)
        except (HTTPException, OSError):
            return self.json(503, {"error": "采集服务不可用，请检查本机数据服务"})
        finally:
            conn.close()

    def do_POST(self):
        if self.path == "/api/control":
            return navigation_post(self)
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            return self.json(400, {"error": "无效请求"})
        if not self.same_origin():
            try:
                self.control_body(524288 if self.path == "/sensors/rtc" else 2048)
            except (TimeoutError, ValueError):
                pass
            return self.json(403, {"error": "仅允许本机控制台操作"})
        if self.path == "/sensors/slam":
            from browser_rtc import network
            try:
                data = self.json_body(1024)
                if not isinstance(data, dict) or data.get("action") not in ("start","stop","sync","status"):
                    raise ValueError("无效建图请求")
                wifi = network(self.server.sensor_port, check_idle=data["action"] == "start")
                return self.json(200, self.server.session.map_action(data["action"], wifi))
            except (ValueError, RuntimeError) as exc:
                return self.json(409, {"error": str(exc)[:120]})
            except (OSError, KeyError):
                return self.json(503, {"error": "采集服务不可用"})
        # Closing with unread POST bytes can reset a loopback connection on Windows.
        if self.path.startswith(("/api/", "/live/")):
            try:
                limit = 2048 if self.path.startswith("/live/api/shortcut/") else 256
                self.control_body(limit)
            except (TimeoutError, ValueError):
                return self.json(400, {"error": "无效控制请求"})
        try:
            if self.path.startswith(SENSORS + "/"):
                return self.sensor_request(self.path[len(SENSORS):])
            return self.dispatch_post()
        except InvalidPayload as exc:
            return self.json(400, {"error": str(exc)})

    def dispatch_post(self):
        if self.path == "/api/simulation":
            payload = self.payload("无效仿真请求", op=str)
            return self.json(*self.server.simulation.request(payload["op"], payload.get("instance")))
        if self.path.startswith("/api/"):
            return self.dispatch_control(self.server.control, self.path)
        if not self.path.startswith("/live/"):
            from webrtc_server import connection_post
            return connection_post(self)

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
            data = self.payload("无效的换向请求", token=str, revision=int, direction=str)
            if not TOKEN.fullmatch(data["token"]):
                raise InvalidPayload("无效的换向请求")
            return self.json(*control.steer(permit, data["token"], data["revision"], data["direction"]))
        if path == "/escape":
            data = self.payload("无效的姿态退出请求", mode=int, version=int)
            return self.json(*control.escape_pose(permit, data["mode"], data["version"]))
        if path.startswith("/api/shortcut/"):
            method = path.removeprefix("/api/shortcut/")
            if method not in KEYS:
                return self.json(404, {"error": "未知快捷键"})
            if self.headers.get("X-AS2-Confirm") != method:
                return self.json(403, {"error": "请确认本次快捷键操作"})
            data = self.payload("无效快捷键参数")
            return self.json(*control.shortcut(method, data, permit))
        from as2_live import request_lease
        marker = request_lease.set(permit)
        try:
            if path == "/attitude":
                return self.json(*control.attitude(self.payload("无效的姿态请求")))
            self.dispatch_control(control, path)
        finally:
            request_lease.reset(marker)


class Dashboard(Console):
    sensor_port = 8780

    def configure(self, ip, source):
        from as2_live import LiveSession
        from webrtc_server import close_session

        super().configure()
        self.default_ip, self.source = ip, source
        self.simulation = Simulation()
        self.cleanup.callback(self.simulation.close)
        self.session = LiveSession()
        self.cleanup.callback(close_session, self.session)
        self.control = Control("demo", lambda _: SimulatedSport())
        self.cleanup.callback(self.control.close)
        self.sample = sample_cloud()


def make_server(port, ip="", source=""):
    return Dashboard(port, DashboardHandler, ip=ip, source=source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--ip", type=IPv4Address)
    parser.add_argument("--source", type=IPv4Address)
    args = parser.parse_args()
    os.environ["NO_PROXY"] = "*"
    with make_server(args.port, str(args.ip or ""), str(args.source or "")) as server:
        server.serve("AS2 dashboard")


if __name__ == "__main__":
    main()
