"""Vite entry and explicit static asset allowlist for loopback services."""
from starlette.responses import FileResponse
from pathlib import Path


WEB_DIR = Path(__file__).resolve().parent
PAGE = "/before/arm-test/python"
POINTCLOUD_PAGE = "/pointcloud"
POINTCLOUD_VIEWER = "/pointcloud/viewer"
CAMERA_PAGE = "/camera"

DIST = WEB_DIR.parent / "frontend/dist"
ASSETS = {
    "/assets/" + file.name: (file, "text/javascript" if file.suffix == ".js" else "text/css")
    for file in (DIST / "assets").glob("*") if file.suffix in (".css", ".js")
}


def workspace(request):
    return FileResponse(DIST / "index.html", media_type="text/html")


def viewer(request):
    return FileResponse(DIST / "viewer.html", media_type="text/html", headers={
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'self'; base-uri 'none'"
    })


PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
}
