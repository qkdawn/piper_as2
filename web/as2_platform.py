"""Data routes shared by the console and the standalone DDS service."""
from functools import lru_cache
import gzip
from pathlib import Path
from starlette.responses import RedirectResponse, Response
from as2_page import ASSETS, workspace
from sensors.bags import catalog, data_root

WEB = Path(__file__).resolve().parent
UI = WEB / "sensors" / "ui"
SENSORS = "/sensors"
DASHBOARD = "http://127.0.0.1:8765"

SENSOR_FILES = ASSETS | {
    "/as2/rig.json": (UI / "as2/rig.json", "application/json"),
    "/as2/LICENSE": (UI / "as2/LICENSE", "text/plain"),
}


@lru_cache(maxsize=1)
def model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


# Only these data endpoints may pass through the dashboard to the DDS process.
SENSOR_READS = ("/resources", "/resources/tasks", "/resources/download", "/simulation/read",
                "/task-status", "/lowstate", "/state", "/cloud", "/replay", "/replay-cloud", "/library", "/library/preview",
                "/maps/list", "/maps/status", "/maps/grid", "/maps/cloud", "/maps/export")
SENSOR_WRITES = ("/resources", "/resources/upload", "/rtc", "/start", "/stop", "/select", "/record", "/finish", "/maps/action")
SENSOR_HEADERS = {
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def sensor_view(request, path, *, standalone):
    """Serve both entry points from the same Vite entry and assets."""
    if path == "/":
        if standalone and request.app.state.server.workspace:
            query = "?" + request.url.query if request.url.query else ""
            return RedirectResponse(DASHBOARD + SENSORS + "/" + query, status_code=302)
        return workspace(request)
    if path.startswith("/walk/"):
        from walk import asset
        status, kind, body = asset(path)
        return Response(body, status, {"Content-Type": kind})
    return Response(status_code=404)


def recent_recordings(limit=3):
    return catalog(data_root(WEB.parent), limit)
