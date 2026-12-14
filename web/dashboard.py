"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
from html import escape
from as2_shortcuts import KEYS
from as2_platform import (SENSORS, SENSOR_FILES, SENSOR_READS, SENSOR_WRITES, WORKSPACE,
                          assets, model, navigation, recent_recordings, sensor_view)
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
from local_http import LocalServer, CONNECTION_HEADERS, loopback, json_body, result, cloud
from lab.mission import MissionRunner
from as2_page import (control_page, ASSETS, CAMERA_PAGE, PAGE_HEADERS, JAVASCRIPT, PAGE, POINTCLOUD_PAGE,
                      POINTCLOUD_VIEWER, WEB_DIR)
from server import dispatch_control, TOKEN
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

VIEWER = WEB_DIR.parent / "script" / "pointcloud"
STATIC = {
    **ASSETS, **WORKSPACE,
    **{SENSORS + path: file for path, file in SENSOR_FILES.items()},
    "/as2/rig.json": (WORKSPACE["/as2/rig.json"][0], "application/json"),
    **assets(WEB_DIR, "dashboard.css rtc.js webrtc.js webrtc.css live.js shortcuts.js drive.css drive.js drive-twin.js "
                      "drive-sticks.js physics.js physics.css overview.js"),
    **assets(WEB_DIR / "navigation", "app.js map.js world.js gait.js teleop.js style.css", "/nav/"),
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
        content = load("overview.html").replace("{twin}", load("twin-panel.html"))
        assets = '<link rel="stylesheet" href="/style.css"><script type="module" src="/overview.js"></script>'

    elif path == "/lab" or (path == "/simulation" and not physics):
        path = "/simulation"
        title, kind = "仿真实验", "navigation"
        assets = '<link rel="stylesheet" href="/nav/style.css"><script type="module" src="/nav/app.js"></script>'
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
    elif path == "/diagnostics":
        from webrtc_server import SERIAL
        title, kind = "WebRTC 只读诊断", "diagnostics"
        sn = os.getenv("UNITREE_SERIAL_NUMBER", "")
        interface = os.getenv("UNITREE_DISCOVERY_IP", source)
        content = load("webrtc.html").format(sn=sn if SERIAL.fullmatch(sn) else "",
                                             source=escape(interface))
        assets += ('<link rel="stylesheet" href="/webrtc.css">'
                   '<script defer src="/rtc.js"></script><script defer src="/webrtc.js"></script>')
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


def navigation_post(request):
    try:
        data = json_body(request)
        if not isinstance(data, dict) or not isinstance(data.get("op"), str):
            raise ValueError
        response = request.app.state.server.navigation.request(data)
    except (ValueError, TimeoutError, RecursionError):
        return JSONResponse({"error": "导航参数无效"}, 400)
    except OSError:
        return JSONResponse({"error": "无法启动仿真，请检查 WSL"}, 503)
    return result(response)


def navigation_resource(request):
    try:
        if request.url.path == "/api/replay":
            return JSONResponse(request.app.state.server.navigation.artifact("demo.json"))
        return Response(model(), media_type="application/octet-stream")
    except (ValueError, OSError, KeyError):
        return JSONResponse({"error": "本地资源不可用"}, 404)


def navigation_state(request):
    return JSONResponse(request.app.state.server.navigation.snapshot(request.headers.get("X-Simulation-Watch")))


def live_observation(control):
    return control.observation() if control else {"connected": False}


class InvalidPayload(ValueError):
    pass


def payload(request, error, **fields):
    try:
        data = json.loads(request.state.body)
    except ValueError:
        raise InvalidPayload(error) from None
    if fields and (not isinstance(data, dict) or any(type(data.get(k)) is not t for k, t in fields.items())):
        raise InvalidPayload(error)
    return data


def workspace(request):
    path = request.url.path
    dest = request.headers.get("Sec-Fetch-Dest")
    if path == "/real" and dest == "document":
        shell = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                 '<link rel="stylesheet" href="/dashboard.css"><script defer src="/rtc.js"></script>'
                 '<iframe data-workbench title="AS2"></iframe>')
        return HTMLResponse(shell)
    headers = {}
    if dest == "iframe" and path != "/diagnostics":
        headers = {k: v.replace("frame-ancestors 'none'", "frame-ancestors 'self'") for k, v in PAGE_HEADERS.items()}
    server = request.app.state.server
    physics = parse_qs(request.url.query).get("mode") == ["mujoco"]
    return HTMLResponse(page(path, server.default_ip, server.source, physics=physics), headers=headers)


def viewer(request):
    csp = "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
    return HTMLResponse((VIEWER / "index.html").read_bytes(), headers={"Content-Security-Policy": csp})


def viewer_script(request):
    js = (VIEWER / "viewer.js").read_text(encoding="utf-8").replace("实时接收", "静态示例")
    return Response(js, media_type=JAVASCRIPT)


def sensors(request):
    return sensor_view(request, request.url.path.removeprefix(SENSORS), standalone=False)


def sensor_request(request):
    route = request.url.path.removeprefix(SENSORS)
    target = route + ("?" + request.url.query if request.url.query else "")
    data = None
    try:
        if request.method == "POST":
            data = json_body(request)
            if not isinstance(data, dict):
                raise ValueError()
            if route == "/rtc":
                peer = request.app.state.server.session.conn
                if not peer or not peer.is_connected:
                    return JSONResponse({"error": "浏览器未连接"}, 409)
                data.update(robot=peer.ip, local=peer.source)
        status, headers, body = loopback(request.app.state.server.sensor_port, target, data, timeout=15)
    except ValueError:
        return JSONResponse({"error": "无效采集请求"}, 400)
    except OSError:
        return JSONResponse({"error": "采集服务不可用，请检查本机数据服务"}, 503)
    forwarded = ("Content-Type", "X-Topic", "X-Sequence", "X-Columns", "X-Valid-Points", "Content-Disposition")
    return Response(body, status, {k: headers[k] for k in forwarded if k in headers})


def slam(request):
    from browser_rtc import network
    try:
        data = json_body(request)
        if not isinstance(data, dict) or data.get("action") not in ("start","stop","sync","status"):
            raise ValueError("无效建图请求")
        wifi = network(request.app.state.server.sensor_port, check_idle=data["action"] == "start")
        return JSONResponse(request.app.state.server.session.map_action(data["action"], wifi), 200)
    except (ValueError, RuntimeError) as exc:
        return JSONResponse({"error": str(exc)[:120]}, 409)
    except (OSError, KeyError):
        return JSONResponse({"error": "采集服务不可用"}, 503)


def command(request):
    server = request.app.state.server
    try:
        if request.url.path == "/api/simulation":
            data = payload(request, "无效仿真请求", op=str)
            return result(server.simulation.request(data["op"], data.get("instance")))
        if request.url.path.startswith("/api/"):
            return dispatch_control(request, server.control, request.url.path)
        return live_command(request)
    except InvalidPayload as exc:
        return JSONResponse({"error": str(exc)}, 400)


def live_command(request):
    control = request.app.state.server.session.control
    if not control:
        if request.url.path == "/live/status":
            return JSONResponse({"connected": False}, 200)
        return JSONResponse({"error": "请先连接 AS2"}, 409)
    lease = request.headers.get("X-AS2-Lease", "")
    permit = (lease, request.headers.get("X-AS2-Input-Epoch", "0"))
    path = request.url.path.removeprefix("/live")
    if path == "/status":
        if request.headers.get("X-AS2-Reset-Input") == "1":
            control.pause(permit)
        return JSONResponse(control.snapshot(lease, background=request.headers.get("X-AS2-Background") == "1"), 200)
    if path == "/pause":
        control.pause(permit)
        return JSONResponse({}, 200)
    if path == "/disable":
        control.disable(lease)
        return JSONResponse({"armed": False}, 200)
    if path == "/api/command/stop":
        return result(control.command("stop"))
    try:
        age = time.time() * 1000 - int(request.headers.get("X-AS2-Time", "0"))
    except (ValueError, OverflowError):
        age = float("inf")
    if not -100 <= age <= 650:
        return JSONResponse({"error": "指令已过期，请重试"}, 409)
    if path == "/enable":
        try:
            options = json.loads(request.state.body or b"{}")
            if (not isinstance(options, dict) or set(options) - {"seat_only"}
                    or type(options.get("seat_only", False)) is not bool):
                raise ValueError
        except ValueError:
            return JSONResponse({"error": "无效控制选项"}, 400)
        return result(control.enable(seat_only=options.get("seat_only", False)))
    if not control.permitted(lease):
        return JSONResponse({"error": "真机控制已锁定"}, 403)
    if path == "/steer":
        data = payload(request, "无效的换向请求", token=str, revision=int, direction=str)
        if not TOKEN.fullmatch(data["token"]):
            raise InvalidPayload("无效的换向请求")
        return result(control.steer(permit, data["token"], data["revision"], data["direction"]))
    if path == "/escape":
        data = payload(request, "无效的姿态退出请求", mode=int, version=int)
        return result(control.escape_pose(permit, data["mode"], data["version"]))
    if path.startswith("/api/shortcut/"):
        method = path.removeprefix("/api/shortcut/")
        if method not in KEYS:
            return JSONResponse({"error": "未知快捷键"}, 404)
        if request.headers.get("X-AS2-Confirm") != method:
            return JSONResponse({"error": "请确认本次快捷键操作"}, 403)
        data = payload(request, "无效快捷键参数")
        return result(control.shortcut(method, data, permit))
    from as2_live import request_lease
    marker = request_lease.set(permit)
    try:
        if path == "/attitude":
            return result(control.attitude(payload(request, "无效的姿态请求")))
        return dispatch_control(request, control, path)
    finally:
        request_lease.reset(marker)


class Dashboard(LocalServer):
    sensor_port = 8780

    def configure(self, ip, source):
        from as2_live import LiveSession
        from webrtc_server import Session, close_session

        self.navigation = MissionRunner()
        self.cleanup.callback(self.navigation.shutdown)
        self.default_ip, self.source = ip, source
        self.simulation = Simulation()
        self.cleanup.callback(self.simulation.close)
        self.session = LiveSession()
        # One connection reservation across the read-only and control sessions.
        self.diagnostics = Session(self.session.lock)
        self.cleanup.callback(close_session, self.diagnostics)
        self.cleanup.callback(close_session, self.session)
        self.control = Control("demo", lambda _: SimulatedSport())
        self.cleanup.callback(self.control.close)
        self.sample = sample_cloud()


def make_server(port, ip="", source=""):
    from webrtc_server import connection_routes

    pages = ("/", "/simulation", "/lab", PAGE, "/real", "/diagnostics", POINTCLOUD_PAGE)
    routes = [
        *(Route(path, workspace) for path in pages),
        Route(SENSORS, lambda _: RedirectResponse(SENSORS + "/", 302)),
        Route(CAMERA_PAGE, lambda _: RedirectResponse("/real#live-camera", 302)),
        *(Route(path, lambda _: RedirectResponse(SENSORS + "/?replay=latest#map/walk", 302)) for path in ("/walk", "/walk/")),
        Route(POINTCLOUD_VIEWER, viewer),
        Route("/viewer.js", viewer_script),
        Route("/cloud", lambda r: cloud(r, r.app.state.server.sample, "demo/stairs", "demo", 1, '"demo"')),
        Route("/favicon.ico", lambda _: Response(status_code=204, media_type="image/x-icon")),
        Route("/navigation", lambda _: RedirectResponse("/lab", 302)),
        Route("/api/state", navigation_state),
        Route("/api/replay", navigation_resource),
        Route("/as2/model.bin", navigation_resource),
        Route("/api/control", navigation_post, methods=["POST"]),
        Route("/api/status", lambda r: result(r.app.state.server.control.status())),
        Route("/api/overview", lambda _: JSONResponse(dict(recordings=recent_recordings(), sensors=SENSORS))),
        Route("/api/overview/live", lambda r: JSONResponse(live_observation(r.app.state.server.session.control))),
        Route("/api/robot-state", lambda r: result(robot_state.read(
            r.app.state.server, parse_qs(r.url.query, keep_blank_values=True), body_snapshots))),
        Route("/api/simulation", lambda r: result(r.app.state.server.simulation.request("state"))),
        Route("/api/{path:path}", command, methods=["POST"]),
        Route("/live/{path:path}", command, methods=["POST"]),
        *connection_routes(),
        *(Route(SENSORS + path, sensors) for path in ("/", "/PCDLoader.js", "/walk/{asset:path}")),
        *(Route(SENSORS + path, sensor_request) for path in SENSOR_READS),
        *(Route(SENSORS + path, sensor_request, methods=["POST"]) for path in SENSOR_WRITES),
        Route(SENSORS + "/slam", slam, methods=["POST"]),
    ]
    return Dashboard(port, routes, files=STATIC, headers=PAGE_HEADERS | CONNECTION_HEADERS, ip=ip, source=source)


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
