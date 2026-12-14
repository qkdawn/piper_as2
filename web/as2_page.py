"""Shared layout for the onboard controls and the local test dashboard."""

from pathlib import Path


WEB_DIR = Path(__file__).resolve().parent
PAGE = "/before/arm-test/python"
POINTCLOUD_PAGE = "/pointcloud"
POINTCLOUD_VIEWER = "/pointcloud/viewer"
CAMERA_PAGE = "/camera"
HTML = "text/html; charset=utf-8"
JAVASCRIPT = "text/javascript; charset=utf-8"
UI_ASSETS = WEB_DIR.parent / ".cache/sensors/assets"
VUE = {"/vue.js": (UI_ASSETS / "node_modules/vue/dist/vue.runtime.global.prod.js", JAVASCRIPT)}
VIEWS = {"/views.js": (WEB_DIR.parent / ".cache/views.js", JAVASCRIPT)}
ASSETS = {
    **VUE, **VIEWS,
    "/assets/as2.css": ("as2.css", "text/css; charset=utf-8"),
    "/assets/sidebar.css": ("sidebar.css", "text/css; charset=utf-8"),
    "/assets/as2.js": ("as2.js", JAVASCRIPT),
    "/assets/as2-camera.js": ("as2-camera.js", JAVASCRIPT),
}
PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}


def template(name, **slots):
    return (WEB_DIR / name).read_text(encoding="utf-8-sig").format(**slots)


def control_page(**live):
    tools = template("control-tools.html", switch=template("layout-switch.html") if live else "",
                     stop="停止移动" if live else "即停")
    parts = dict(tools=tools, status=template("control-status.html"), keyboard=template("keyboard.html"))
    if not live:
        return template("control.html", heading="Python 动作控制", groups="", **parts)
    groups = template("drive-groups.html", speeds=live.pop("speeds"), poses=live.pop("poses"))
    controls = template("control.html", heading="动作控制", groups=groups, tools="", status="", keyboard="")
    return template("live.html", controls=controls, **parts, **live)


def render_page(path, *, dashboard=False):
    control_url = "/" if dashboard else PAGE
    active_url = control_url if path in {"/", PAGE} else path
    tabs = [(control_url, "机械狗测试")]
    if dashboard:
        tabs.extend((
            (POINTCLOUD_PAGE, "机械狗点云测试"),
            (CAMERA_PAGE, "机械狗相机测试"),
        ))
    if path == POINTCLOUD_PAGE:
        content = f'<iframe class="pointcloud-viewer" src="{POINTCLOUD_VIEWER}" title="机械狗实时点云"></iframe>'
        script = ""
    elif path == CAMERA_PAGE:
        content = (WEB_DIR / "camera.html").read_text(encoding="utf-8")
        script = '<script defer src="/assets/as2-camera.js"></script>'
    else:
        content = control_page()
        script = '<script defer src="/assets/as2.js"></script>'
    links = []
    for url, label in tabs:
        current = ' aria-current="page"' if url == active_url else ""
        links.append(f'<a href="{url}"{current}>{label}</a>')
    return (WEB_DIR / "index.html").read_text(encoding="utf-8").format(
        control_url=control_url, tabs="\n".join(links), content=content, script=script,
    ).encode()
