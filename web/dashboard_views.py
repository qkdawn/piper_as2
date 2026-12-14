"""Render workbench pages and serve only explicitly registered static assets."""

import gzip
import three_assets
from functools import lru_cache
import json
from html import escape

from as2_control import DRIVE_SPEEDS, POSE_PROFILES
from as2_shortcuts import KEYS
from as2_page import HTML, ASSETS, JAVASCRIPT, PAGE, POINTCLOUD_PAGE, POINTCLOUD_VIEWER, WEB_DIR
from as2_platform import UI, SENSORS, navigation

_VIEWER = WEB_DIR.parent / "script" / "pointcloud"
_STATIC = {
    **ASSETS,
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/live.js": ("live.js", JAVASCRIPT),
    "/shortcuts.js": ("shortcuts.js", JAVASCRIPT),
    "/drive.css": ("drive.css", "text/css; charset=utf-8"),
    "/drive.js": ("drive.js", JAVASCRIPT),
    "/drive-twin.js": ("drive-twin.js", JAVASCRIPT),
    "/drive-sticks.js": ("drive-sticks.js", JAVASCRIPT),
    "/archive.js": ("archive.js", JAVASCRIPT),
    "/lab.js": ("lab/ui.js", JAVASCRIPT),
    "/nav/app.js": ("navigation/app.js", JAVASCRIPT),
    "/nav/world.js": ("navigation/world.js", JAVASCRIPT),
    "/nav/gait.js": ("navigation/gait.js", JAVASCRIPT),
    "/nav/input.js": ("navigation/input.js", JAVASCRIPT),
    "/nav/teleop.js": ("navigation/teleop.js", JAVASCRIPT),
    "/nav/map.js": ("navigation/map.js", JAVASCRIPT),
    "/nav/style.css": ("navigation/style.css", "text/css; charset=utf-8"),
    "/physics.js": ("physics.js", JAVASCRIPT),
    "/physics.css": ("physics.css", "text/css; charset=utf-8"),
    "/workspace.css": ("workspace.css", "text/css"),
    "/workspace.js": ("workspace.js", "text/javascript"),
    "/platform.css": ("platform.css", "text/css; charset=utf-8"),
    "/overview.js": ("overview.js", JAVASCRIPT),
    "/style.css": ("sensors/ui/style.css", "text/css; charset=utf-8"),
    "/as2/rig.json": ("sensors/ui/as2/rig.json", "application/json"),
    "/as2/LICENSE": ("sensors/ui/as2/LICENSE", "text/plain"),
    "/twin.js": ("sensors/ui/twin.js", JAVASCRIPT),
    "/scene.js": ("sensors/ui/scene.js", JAVASCRIPT),
}


@lru_cache(maxsize=1)
def _model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


def page(path, default_ip, source, *, physics=False):
    def load(name):
        return (WEB_DIR / name).read_text(encoding="utf-8-sig")

    path = "/simulation" if path == PAGE else path
    actions = ""
    kind = "controls-page"
    assets = (
        '<link rel="stylesheet" href="/assets/sidebar.css">'
        '<link rel="stylesheet" href="/assets/as2.css"><link rel="stylesheet" href="/dashboard.css">'
    )
    if path == "/":
        title, kind = "工作台", "overview"
        content = load("overview.html").format(
            twin=load("twin-panel.html"),
            data_url=SENSORS + "/?replay=latest#library",
            data_label="查看全部",
        )
        assets = (
            '<link rel="stylesheet" href="/style.css"><script type="module" src="/overview.js"></script>'
        )

    elif path == "/lab" or (path == "/simulation" and not physics):
        path = "/simulation"
        title, kind = "仿真实验", "navigation"
        assets = (
            '<link rel="stylesheet" href="/nav/style.css"><script type="module" src="/lab.js"></script>'
        )
        content = load("lab/index.html")
        actions = '<button id="power" class="subtle" hidden>结束仿真</button>'
    elif path == "/simulation" and physics:
        title, kind = "物理仿真", "physics"
        actions = '<a class="primary-action" href="/simulation">返回仿真实验</a>'
        assets = (
            '<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/physics.css">'
            '<script type="module" src="/physics.js"></script>'
        )
        content = load("physics.html").replace("{twin}", load("twin-panel.html"))
    elif path == POINTCLOUD_PAGE:
        title = "点云示例"
        actions = '<a class="primary-action" href="/simulation">返回仿真实验</a>'
        content = (
            f'<iframe class="pointcloud-viewer" src="{POINTCLOUD_VIEWER}" title="静态示例点云"></iframe>'
        )
    elif path == "/real":
        title = "真机控制"
        content = load("control.html").replace("Python 动作控制", "动作控制")
        kind = "driving"
        content = content.replace('data-speeds=""', f'data-speeds="{escape(json.dumps(DRIVE_SPEEDS))}"')
        content = content.replace('data-poses=""', f'data-poses="{escape(json.dumps(POSE_PROFILES))}"')
        shortcuts = load("shortcuts.html").replace(
            "{bindings}", escape(json.dumps(KEYS, ensure_ascii=False))
        )
        content = load("live.html").format(
            ip=escape(default_ip),
            source=escape(source),
            controls=content.replace("即停 ", "停止移动 "),
            shortcuts=shortcuts,
        )
        assets = (
            '<link rel="stylesheet" href="/drive.css">'
            '<script defer src="/live.js"></script><script defer src="/shortcuts.js"></script>'
            '<script defer src="/drive-sticks.js"></script><script defer src="/drive.js"></script>'
        )
        assets += '<script defer src="/assets/input.js"></script><script defer src="/assets/as2.js"></script>'
    else:
        raise ValueError(f"Unknown dashboard page: {path}")
    return (
        load("platform.html")
        .format(
            title=title, kind=kind, nav=navigation(path), actions=actions, assets=assets, content=content
        )
        .encode()
    )


def static_asset(path):
    """Return the MIME type and payload for a public asset, or None for other routes."""
    if path == "/as2/model.bin":
        return "application/octet-stream", _model()
    if path == POINTCLOUD_VIEWER:
        return HTML, (_VIEWER / "index.html").read_bytes()
    if path == "/viewer.js":
        js = (_VIEWER / "viewer.js").read_text(encoding="utf-8").replace("实时接收", "静态示例")
        return JAVASCRIPT, js.encode()
    if path in three_assets.MODULES:
        return JAVASCRIPT, three_assets.module(path)
    if path in _STATIC:
        name, mime = _STATIC[path]
        file = WEB_DIR / name
        if file.is_file():
            return mime, file.read_bytes()
    return None
