"""AS2 keyboard console. Simulation and live traffic use distinct URL namespaces."""
import argparse
import json
import os
from contextlib import asynccontextmanager
from html import escape
from ipaddress import IPv4Address
from urllib.parse import parse_qs

import httpx
import robot_state
from as2_control import DRIVE_SPEEDS, POSE_PROFILES, Control
from as2_demo import SimulatedSport, sample_cloud
from as2_page import (
    ASSETS,
    CAMERA_PAGE,
    JAVASCRIPT,
    PAGE,
    PAGE_HEADERS,
    POINTCLOUD_PAGE,
    POINTCLOUD_VIEWER,
    WEB_DIR,
    control_page,
)
from as2_platform import (
    NAV_FILES,
    SENSOR_FILES,
    SENSORS,
    WORKSPACE,
    assets,
    navigation,
    recent_recordings,
    sensor_routes,
)
from as2_shortcuts import KEYS
from as2_snapshots import body_snapshots
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from local_http import CONNECTION_HEADERS, cloud, http_error, result
from navigation import Console
from runtime_config import DASHBOARD_PORT, SENSOR_PORT
from sensor_worker import SensorWorker
from simulation.manager import Simulation
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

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
        content = load("overview.html").replace("{twin}", load("twin-panel.html"))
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


def workspace(request):
    path = request.url.path
    dest = request.headers.get("Sec-Fetch-Dest")
    if path == "/real" and dest == "document":
        shell = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                 '<link rel="stylesheet" href="/dashboard.css"><script defer src="/rtc.js"></script>'
                 '<iframe data-workbench title="AS2"></iframe>')
        return HTMLResponse(shell)
    headers = {}
    if dest == "iframe":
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


api = APIRouter()


@api.get("/health/live")
async def live():
    return {"live": True}


@api.get("/health/services")
async def services(request: Request):
    server = request.app.state.server
    dds = server.worker.health() if server.worker else {"status": "external"}
    if not server.worker or server.worker.running:
        try:
            response = await request.app.state.client.get(f"http://127.0.0.1:{server.sensor_port}/health/ready",
                                                          timeout=.75)
            if not response.is_success or response.json().get("ready") is not True:
                raise ValueError
            dds.update(available=True, running=True)
        except (ValueError, AttributeError, httpx.HTTPError):
            dds.update(available=False, error="数据服务未就绪")
    workers = {"navigation": server.navigation.health(), "simulation": server.simulation.health(), "dds": dds}
    return {"services": workers, "connected": bool(server.session.control),
            "degraded": any(s.get("available") is False or s["status"] == "failed" for s in workers.values())}


@api.post("/health/services/dds/start")
async def start_dds(request: Request):
    worker = request.app.state.server.worker
    if not worker or worker.health()["running"]:
        raise HTTPException(409, "当前数据进程不需要启动")
    await worker.start(request.app.state.client)
    if not worker.running:
        raise HTTPException(503, worker.error)
    return worker.health()


async def invalid_request(request, exc):
    return JSONResponse({"error": "无效请求"}, 400)


class Dashboard(Console):
    def create_app(self, **options):
        from control_api import router
        from sensor_api import router as sensor_router

        app = FastAPI(**options, docs_url=None, redoc_url=None, openapi_url=None)
        app.add_exception_handler(RequestValidationError, invalid_request)
        app.add_exception_handler(HTTPException, http_error)
        app.include_router(sensor_router)
        app.include_router(api)
        app.include_router(router)
        return app

    @asynccontextmanager
    async def lifespan(self, app):
        async with super().lifespan(app), httpx.AsyncClient(trust_env=False, timeout=15) as client:
            self.initialize()
            app.state.client = client
            if self.worker:
                await self.worker.start(client)
            yield

    def configure(self, ip, source, sensor_port, sensor_args):
        self.default_ip, self.source = ip, source
        self.sensor_port = sensor_port
        self.worker = None
        if sensor_args is not None:
            self.worker = SensorWorker(sensor_port, sensor_args)
            self.cleanup.callback(self.worker.close)

    def initialize(self):
        from as2_live import LiveSession
        from webrtc_server import close_session

        super().configure()
        self.simulation = Simulation()
        self.cleanup.callback(self.simulation.close)
        self.session = LiveSession()
        self.cleanup.callback(close_session, self.session)
        self.control = Control("demo", lambda _: SimulatedSport())
        self.cleanup.callback(self.control.close)
        self.sample = sample_cloud()


def make_server(port, ip="", source="", *, sensor_port=SENSOR_PORT, sensor_args=None):
    from webrtc_server import connection_routes

    pages = ("/", "/simulation", "/lab", PAGE, "/real", POINTCLOUD_PAGE)
    routes = [
        *(Route(path, workspace) for path in pages),
        Route(SENSORS, lambda _: RedirectResponse(SENSORS + "/", 302)),
        Route(CAMERA_PAGE, lambda _: RedirectResponse("/real#live-camera", 302)),
        *(Route(path, lambda _: RedirectResponse(SENSORS + "/?replay=latest#map", 302)) for path in ("/walk", "/walk/")),
        Route(POINTCLOUD_VIEWER, viewer),
        Route("/viewer.js", viewer_script),
        Route("/cloud", lambda r: cloud(r, r.app.state.server.sample, "demo/stairs", "demo", 1, '"demo"')),
        Route("/favicon.ico", lambda _: Response(status_code=204, media_type="image/x-icon")),
        Route("/api/status", lambda r: result(r.app.state.server.control.status())),
        Route("/api/overview", lambda _: JSONResponse(dict(recordings=recent_recordings(), sensors=SENSORS))),
        Route("/api/overview/live", lambda r: JSONResponse(live_observation(r.app.state.server.session.control))),
        Route("/api/robot-state", lambda r: result(robot_state.read(
            r.app.state.server, parse_qs(r.url.query, keep_blank_values=True), body_snapshots))),
        Route("/api/simulation", lambda r: result(r.app.state.server.simulation.request("state"))),
        *connection_routes(),
        *sensor_routes(standalone=False),
    ]
    return Dashboard(port, routes, files=STATIC, headers=PAGE_HEADERS | CONNECTION_HEADERS,
                     ip=ip, source=source, sensor_port=sensor_port, sensor_args=sensor_args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DASHBOARD_PORT)
    parser.add_argument("--ip", type=IPv4Address)
    parser.add_argument("--source", type=IPv4Address)
    parser.add_argument("--sensors", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.environ["NO_PROXY"] = "*"
    with make_server(args.port, str(args.ip or ""), str(args.source or ""), sensor_args=args.sensors) as server:
        server.serve("AS2 dashboard")


if __name__ == "__main__":
    main()
