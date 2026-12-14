"""MuJoCo / Nav2 simulation console. Bound to loopback, no robot connections."""
import argparse
import sqlite3
import time
import uuid

from lab.mission import MissionRunner, NavigationCommand
from runtime_config import NAVIGATION_PORT, SENSOR_PORT
from pydantic import JsonValue, TypeAdapter

archive_data = TypeAdapter(dict[str, JsonValue])
from as2_page import PAGE_HEADERS
from local_http import LocalServer, json_body, loopback, result
from resource_store import job_list, roots, write_frames
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from as2_platform import SENSOR_FILES, WEB, model
from as2_page import DIST

CACHE = WEB.parent / ".cache"


def archive(request):
    """Record only historical data. Resource jobs remain owned by the sensor service."""
    try:
        if request.method == "GET":
            return JSONResponse({"tasks": job_list(), "path": str(roots()[0])})
        data = json_body(request, archive_data)
        if not isinstance(data, dict):
            raise ValueError
        if data.get("op") in ("cancel", "configure", "clear"):
            status, _, body = loopback(request.app.state.server.sensor_port, "/resources", request.state.body, timeout=4)
            return Response(body, status, media_type="application/json")
        if "op" in data:
            raise ValueError
        return JSONResponse(write_frames(data))
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return JSONResponse({"error": "仿真记录或存储参数无效"}, 400)
    except (OSError, sqlite3.Error):
        return JSONResponse({"error": "数据服务或存储不可用，请检查本机服务和存储空间"}, 503)


def navigation_post(request):
    try:
        data = json_body(request, NavigationCommand)
        response = request.app.state.server.navigation.request(data.model_dump())
    except (ValueError, TimeoutError, RecursionError):
        return JSONResponse({"error": "导航参数无效"}, 400)
    except OSError:
        return JSONResponse({"error": "无法启动仿真，请检查 WSL"}, 503)
    return result(response)


def resource(request):
    try:
        if request.url.path == "/api/replay":
            return JSONResponse(request.app.state.server.navigation.artifact("demo.json"))
        if request.url.path == "/as2/model.bin":
            return Response(model(), media_type="application/octet-stream")
        return HTMLResponse((DIST / "navigation.html").read_bytes())
    except (ValueError, OSError, KeyError):
        return JSONResponse({"error": "本地资源不可用"}, 404)


def state(request):
    return JSONResponse(request.app.state.server.navigation.snapshot(request.headers.get("X-Simulation-Watch")))


class Console(LocalServer):
    sensor_port = SENSOR_PORT

    def __init__(self, port, routes=None, *, files=SENSOR_FILES, headers=PAGE_HEADERS, **options):
        if routes is None:
            routes = [Route("/", resource), Route("/navigation", resource)]
        super().__init__(port, [
            Route("/api/state", state), Route("/api/replay", resource), Route("/as2/model.bin", resource),
            Route("/api/archive", archive, methods=["GET", "POST"]),
            Route("/api/control", navigation_post, methods=["POST"]), *routes,
        ], files=files, headers=headers, **options)

    def configure(self):
        self.navigation = MissionRunner()
        self.cleanup.callback(self.navigation.close)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=NAVIGATION_PORT)
    parser.add_argument("--stop",action="store_true")
    args = parser.parse_args()
    marker = CACHE / f"navigation-{args.port}.run"
    if args.stop:
        if marker.exists():
            token = uuid.UUID(hex=marker.read_text("ascii")).hex
            marker.with_name("end-"+token).touch()
            for _ in range(120):
                if not marker.exists() or marker.read_text("ascii")!=token:
                    return
                time.sleep(.1)
            raise SystemExit("未收到退出确认")
        return
    with Console(args.port) as app:
        token = uuid.uuid4().hex
        marker.parent.mkdir(exist_ok=True,parents=True)
        stop = marker.with_name("end-"+token)
        marker.write_text(token,encoding="ascii")
        try:
            app.serve("MuJoCo / Nav2", stop_file=stop)
        finally:
            stop.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)


if __name__=="__main__":
    main()
