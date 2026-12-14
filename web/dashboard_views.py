"""Render workbench pages and serve only explicitly registered static assets."""

import gzip
from functools import lru_cache
from as2_page import (
    HTML,
    ASSETS,
    CAMERA_PAGE,
    JAVASCRIPT,
    PAGE,
    POINTCLOUD_PAGE,
    POINTCLOUD_VIEWER,
    WEB_DIR,
)
from as2_platform import UI, SENSORS, navigation

_VIEWER = WEB_DIR.parent / "script" / "pointcloud"
_STATIC = {
    **ASSETS,
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/live.js": ("live.js", JAVASCRIPT),
    "/lab.js": ("lab/ui.js", JAVASCRIPT),
    "/nav/app.js": ("navigation/app.js", JAVASCRIPT),
    "/nav/world.js": ("navigation/world.js", JAVASCRIPT),
    "/nav/map.js": ("navigation/map.js", JAVASCRIPT),
    "/nav/style.css": ("navigation/style.css", "text/css; charset=utf-8"),
    "/physics.js": ("physics.js", JAVASCRIPT),
    "/physics.css": ("physics.css", "text/css; charset=utf-8"),
    "/platform.css": ("platform.css", "text/css; charset=utf-8"),
    "/overview.js": ("overview.js", JAVASCRIPT),
    "/style.css": ("sensors/ui/style.css", "text/css; charset=utf-8"),
    "/as2/rig.json": ("sensors/ui/as2/rig.json", "application/json"),
    "/as2/LICENSE": ("sensors/ui/as2/LICENSE", "text/plain"),
    "/twin.js": ("sensors/ui/twin.js", JAVASCRIPT),
    "/scene.js": ("sensors/ui/scene.js", JAVASCRIPT),
}
for module in ("three.module.min.js", "three.core.min.js"):
    _STATIC["/" + module] = (
        WEB_DIR.parent / ".cache/sensors/assets/node_modules/three/build" / module,
        JAVASCRIPT,
    )


@lru_cache(maxsize=1)
def _model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


def page(path, default_ip, source, *, physics=False, offline=False):
    def load(name):
        return (WEB_DIR / name).read_text(encoding="utf-8-sig")

    path = "/simulation" if path == PAGE else path
    actions = ""
    kind = "controls-page"
    assets = (
        '<link rel="stylesheet" href="/assets/sidebar.css">'
        '<link rel="stylesheet" href="/assets/as2.css"><link rel="stylesheet" href="/dashboard.css">'
    )
    if offline and path in ("/real", CAMERA_PAGE):
        title = "真机控制" if path == "/real" else "前置相机"
        content = '<section class="offline-note">当前服务仅运行离线实验，设备连接已关闭。</section>'
        actions = '<a class="primary-action" href="/lab">导航与遥操作 →</a>'
    elif path == "/":
        title, kind = "平台总览", "overview"
        content = load("overview.html").format(
            twin=load("twin-panel.html"),
            data_url=SENSORS + ("/?replay=latest" if offline else "/"),
            data_label="去回放" if offline else "去采集",
        )
        assets = (
            '<link rel="stylesheet" href="/style.css"><script type="module" src="/overview.js"></script>'
        )
        actions = f'<a class="primary-action" href="{SENSORS}/?replay=latest">本地回放 →</a>'
    elif path == "/lab":
        title, kind = "仿真导航", "navigation"
        assets = '<link rel="stylesheet" href="/nav/style.css"><script type="module" src="/lab.js" data-walk="/walk"></script>'
        content = load("lab/index.html")
        actions = '<button id="power" class="subtle" hidden>结束仿真</button>'
    elif path == "/simulation" and physics:
        title, kind = "物理仿真", "physics"
        actions = '<a class="primary-action" href="/simulation">键盘演示</a>'
        assets = (
            '<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/physics.css">'
            '<script type="module" src="/physics.js"></script>'
        )
        content = load("physics.html").replace("{twin}", load("twin-panel.html"))
    elif path == POINTCLOUD_PAGE:
        title = "点云示例"
        content = (
            f'<iframe class="pointcloud-viewer" src="{POINTCLOUD_VIEWER}" title="静态示例点云"></iframe>'
        )
    elif path == CAMERA_PAGE:
        title = "前置相机"
        content = load("camera.html")
        assets += '<script defer src="/assets/as2-camera.js"></script>'
    else:
        live = path == "/real"
        title = "真机控制" if live else "模拟控制"
        content = load("control.html").replace("Python 动作控制", "动作控制")
        if live:
            content = load("live.html").format(ip=default_ip, source=source) + content.replace(
                "即停 ", "停止移动 "
            )
            assets += '<script defer src="/live.js"></script>'
        else:
            actions = '<a class="primary-action" href="/simulation?mode=mujoco">MuJoCo 物理仿真 →</a>'
        assets += '<script defer src="/assets/as2.js"></script>'
    if offline:
        actions = '<span class="offline-flag">离线</span>' + actions
    return (
        load("platform.html")
        .format(
            title=title,
            kind=kind,
            nav=navigation(path, offline),
            actions=actions,
            assets=assets,
            content=content,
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
    if path in _STATIC:
        name, mime = _STATIC[path]
        file = WEB_DIR / name
        if file.is_file():
            return mime, file.read_bytes()
    return None
