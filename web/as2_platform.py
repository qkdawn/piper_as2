"""Data routes shared by the console and the standalone DDS service."""
from functools import lru_cache
import gzip
from pathlib import Path
from starlette.responses import RedirectResponse, Response
from runtime_config import DASHBOARD_PORT
from as2_page import ASSETS, workspace
from sensors.bags import catalog, data_root
from resource_store import roots, labels

WEB = Path(__file__).resolve().parent
UI = WEB / "sensors" / "ui"
SENSORS = "/sensors"
DASHBOARD = f"http://127.0.0.1:{DASHBOARD_PORT}"

SENSOR_FILES = ASSETS | {
    "/as2/rig.json": (UI / "as2/rig.json", "application/json"),
    "/as2/LICENSE": (UI / "as2/LICENSE", "text/plain"),
}


@lru_cache(maxsize=1)
def model():
    return gzip.decompress((UI / "as2/model.bin.gz").read_bytes())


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
    names = labels()
    recordings = {}
    for folder in [*(base / "recordings" for base in roots()), data_root(WEB.parent)]:
        for item in catalog(folder, None):
            key = item["name"]
            alias, deleted = names.get(key, (None, 0))
            if deleted:
                continue
            if alias:
                item["title"] = alias
            recordings.setdefault(key, item)
    return sorted(recordings.values(), key=lambda row: (row["created"], row["name"]), reverse=True)[:limit]
