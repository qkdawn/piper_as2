"""Shared navigation for the local console and read-only sensor service."""

from functools import lru_cache
import gzip
from pathlib import Path
from starlette.responses import HTMLResponse, RedirectResponse, Response
from as2_page import VUE, VIEWS
from sensors.bags import catalog, data_root

WEB = Path(__file__).resolve().parent
UI = WEB / "sensors" / "ui"
SENSORS = "/sensors"
DASHBOARD = "http://127.0.0.1:8765"
THREE = WEB.parent / ".cache/sensors/assets/node_modules/three/build"
MIME = {".css": "text/css", ".js": "text/javascript", ".html": "text/html",
        ".json": "application/json", "": "text/plain"}


def assets(folder, names, prefix="/"):
    """Build a fixed allowlist. Request paths never reach the filesystem directly."""
    return {prefix + name: (folder / name, MIME[Path(name).suffix] + "; charset=utf-8") for name in names.split()}


TWIN = VUE | VIEWS | assets(UI, "as2/rig.json as2/LICENSE twin.js scene.js") | assets(
    THREE, "three.module.min.js three.core.min.js")
WORKSPACE = TWIN | assets(WEB, "workspace.css workspace.js platform.css") | assets(UI, "style.css")
NAV_FILES = "app.js map.js world.js gait.js teleop.js style.css"


@lru_cache(maxsize=1)
def model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


NAV = [
    ("", [
        ("/", "工作台", "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z"),
    ]),
    ("机器人", [
        ("/real", "真机控制", "M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1"),
        ("collect", "感知采集", "M21.8 10a10 10 0 1 1-7.7-7.8M17 11a5 5 0 1 1-4-4M12 12l9-9M12 12h.1"),
        ("map", "地图导航", "M3 5l6-3 6 3 6-3v17l-6 3-6-3-6 3zM9 2v17m6-14v17"),
    ]),
    ("研发", [
        ("/simulation", "仿真实验", "M12 2 2.8 7v10l9.2 5 9.2-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5"),
        ("replay", "数据中心", "M4 6a8 3.5 0 1 0 16 0 8 3.5 0 1 0-16 0v12a8 3.5 0 0 0 16 0V6M4 12a8 3.5 0 0 0 16 0"),
    ]),
]

def navigation(active, *, standalone=False):
    if active == "/pointcloud":
        active = "/simulation"
    console, data = (DASHBOARD, "") if standalone else ("", SENSORS)
    logo = ' title="Unitree AS2" aria-label="Unitree AS2"' if active == "/real" else ""
    html = [f'<aside class="rail"><a class="platform-logo" href="{console}/"{logo}>'
            '<svg viewBox="0 0 40 40"><path d="M5 27V12L20 3l15 9v16l-15 9-9-5V17l9-5 9 5v8l-9 5"/></svg>'
            'Unitree AS2</a><nav aria-label="平台导航">']
    for label, items in NAV:
        if label:
            html.append(f'<span>{label}</span>')
        for key, title, icon in items:
            url = {"collect": data + "/", "map": data + "/?replay=latest#map",
                   "replay": data + "/?replay=latest#library"}.get(key, console + key)
            current = ' aria-current="page"' if key == active else ""
            html.append(f'<a href="{url}" data-page="{key}" title="{title}" aria-label="{title}"{current}><svg aria-hidden="true" viewBox="0 0 24 24">'
                        f'<path d="{icon}"/></svg>{title}</a>')
    html.append(f'</nav><a class="preferences" href="{console}/?settings" title="系统设置" aria-label="系统设置">'
                '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M9.5 3 10 2h4l.6 2.4 2.1 1.2L19 5l2 3.5-1.8 1.9v3.2l1.8 1.9-2 3.5-2.3-.6-2.1 1.2L14 22h-4l-.6-2.4-2.1-1.2L5 19l-2-3.5 1.8-1.9v-3.2L3 8.5 5 5l2.3.6 2.1-1.2zM8.5 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0"/></svg>系统设置</a></aside>')
    return "".join(html)


SENSOR_FILES = WORKSPACE | assets(UI, "pcd.js mapping.js mapping.css mapping.html capture.js task.js center.js "
                                      "replay.js library.js data-center.css")


# Only these data endpoints may pass through the dashboard to the DDS process.
SENSOR_READS = ("/state", "/cloud", "/replay", "/replay-cloud", "/library", "/library/preview",
                "/maps/list", "/maps/status", "/maps/grid", "/maps/cloud", "/maps/export")
SENSOR_WRITES = ("/rtc", "/start", "/stop", "/select", "/record", "/finish", "/maps/action")
SENSOR_HEADERS = {
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def sensor_view(request, path, *, standalone):
    """Serve both entry points from the same templates, assets and viewer."""
    if path == "/":
        if standalone and request.app.state.server.workspace:
            query = "?" + request.url.query if request.url.query else ""
            return RedirectResponse(DASHBOARD + SENSORS + "/" + query, status_code=302)
        csp = SENSOR_HEADERS["Content-Security-Policy"]
        if not standalone:
            csp = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        replay = any(request.query_params.getlist("replay"))
        return HTMLResponse(sensor_page(replay, standalone=standalone), headers={"Content-Security-Policy": csp})
    if path == "/PCDLoader.js":
        return Response(pcd_loader(), headers={"Content-Type": "text/javascript", "Cache-Control": "no-cache"})
    if path.startswith("/walk/"):
        from walk import asset
        status, kind, body = asset(path)
        return Response(body, status, {"Content-Type": kind})
    return Response(status_code=404)


def pcd_loader():
    loader = THREE.parent / "examples/jsm/loaders/PCDLoader.js"
    return loader.read_bytes().replace(b"from 'three'", b"from './three.module.min.js'")


def sensor_page(replay, *, standalone=True):
    active = "replay" if replay else "collect"
    title = "数据中心" if replay else "感知采集"
    def load(name):
        return (UI / name).read_text(encoding="utf-8-sig").strip()

    header, main = load("replay-views.html" if replay else "capture.html").split("<!--MAIN-->")
    alarm = '<span>更新中断 <strong id="alarm">—</strong></span>'
    content = main.format(
        dashboard=DASHBOARD if standalone else "", diagnostics=load("diagnostics.html").format(alarm="" if replay else alarm),
        options=load("point-options.html"),
        cloud=load("cloud.html").format(message="" if replay else "等待真实 PointCloud2"),
        twin="" if replay else (WEB / "twin-panel.html").read_text(encoding="utf-8-sig"),
    )
    return load("index.html").format(mode="replay" if replay else "capture", rail=navigation(active, standalone=standalone),
                                     rtc='' if standalone or replay else '<script defer src="/rtc.js"></script>',
                                     title=title, header=header, main=content).encode()


def recent_recordings(limit=3):
    return catalog(data_root(WEB.parent), limit)
