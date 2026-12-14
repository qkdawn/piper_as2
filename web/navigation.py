"""MuJoCo / Nav2 simulation console. Bound to loopback, no robot connections."""
import argparse
import time
import uuid

from lab.mission import MissionRunner, NavigationCommand
from runtime_config import NAVIGATION_PORT
from as2_page import PAGE_HEADERS
from local_http import LocalServer, json_body, result
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from as2_platform import NAV_FILES, TWIN, WEB, assets, model

CACHE = WEB.parent / ".cache"
UI = WEB / "navigation"
FILES = TWIN | assets(UI, NAV_FILES)


def navigation_post(request):
    try:
        data = json_body(request, NavigationCommand)
        response = request.app.state.server.navigation.request(data.model_dump())
    except (ValueError, TimeoutError, RecursionError):
        return JSONResponse({"error": "导航参数无效"}, 400)
    except OSError:
        return JSONResponse({"error": "无法启动仿真，请检查 WSL"}, 503)
    return result(response)


def resource(load):
    def endpoint(request):
        try:
            return load(request)
        except (ValueError, OSError, KeyError):
            return JSONResponse({"error": "本地资源不可用"}, 404)

    return endpoint


@resource
def console_page(request):
    return HTMLResponse((UI / "index.html").read_bytes().replace(
        b"<!--NAVIGATION-->", (WEB / "lab/index.html").read_bytes()))


@resource
def replay(request):
    return JSONResponse(request.app.state.server.navigation.artifact("demo.json"))


@resource
def robot_model(request):
    return Response(model(), media_type="application/octet-stream")


def state(request):
    return JSONResponse(request.app.state.server.navigation.snapshot(request.headers.get("X-Simulation-Watch")))


class Console(LocalServer):
    def __init__(self, port, routes=None, *, files=FILES, headers=PAGE_HEADERS, **options):
        if routes is None:
            routes = [Route("/", console_page), Route("/navigation", console_page)]
        super().__init__(port, [
            Route("/api/state", state), Route("/api/replay", replay), Route("/as2/model.bin", robot_model),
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
