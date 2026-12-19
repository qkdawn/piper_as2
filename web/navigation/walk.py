"""Read-only offline planner page and standalone export."""
import json

from mapping.grid_io import MAP, reference_grid
from runtime_config import DIST


def data(request):
    from starlette.responses import JSONResponse

    try:
        return JSONResponse(reference_grid())
    except (OSError, ValueError, KeyError, TypeError):
        return JSONResponse(None, 422)


def routes(prefix=""):
    from starlette.responses import FileResponse
    from starlette.routing import Route

    def page(request):
        return FileResponse(DIST / "walk.html", media_type="text/html")

    base = prefix + "/walk"
    return [*(Route(base + suffix, page) for suffix in ("", "/", "/index.html")), Route(base + "/data.json", data)]


def export(target, folder=MAP):
    """Embed only validated map data in the self-contained Vite artifact."""
    html = (DIST / "export/walk.html").read_bytes()
    data = json.dumps(reference_grid(folder), allow_nan=False).replace("<", "\\u003c").encode()
    slot = b'id="grid">null</script>'
    if html.count(slot) != 1:
        raise ValueError("Invalid walk export template")
    target.write_bytes(html.replace(slot, b'id="grid">' + data + b"</script>"))
