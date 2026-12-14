"""MuJoCo / Nav2 simulation console. Bound to loopback, no robot connections."""
import argparse
import threading
import time
import uuid

from lab.mission import MissionRunner
from local_http import LocalHandler, LocalServer

from as2_platform import NAV_FILES, TWIN, WEB, assets, model

CACHE = WEB.parent / ".cache"
UI = WEB / "navigation"
FILES = TWIN | assets(UI, NAV_FILES)


def navigation_replay(req):
    try:
        return 200, req.server.navigation.artifact("demo.json")
    except (ValueError, OSError, KeyError):
        return 404, {"error": "本地资源不可用"}


NAVIGATION_READS = {
    "/api/state": lambda req: (200, req.server.navigation.snapshot(req.headers.get("X-Simulation-Watch"))),
    "/api/replay": navigation_replay,
}


def navigation_post(req):
    req.close_connection = True
    if req.path != "/api/control" or not req.same_origin():
        return req.json(403, {})
    try:
        data = req.json_body(2048)
        if not isinstance(data, dict) or not isinstance(data.get("op"), str):
            raise ValueError
        response = req.server.navigation.request(data)
    except (ValueError, TimeoutError, RecursionError):
        return req.json(400, {"error": "导航参数无效"})
    except OSError:
        return req.json(503, {"error": "无法启动仿真，请检查 WSL"})
    req.json(*response)


class Handler(LocalHandler):
    files = FILES
    parse_query = True
    reads = NAVIGATION_READS
    do_POST = navigation_post

    def get(self, path):
        try:
            if path == "/as2/model.bin":
                return self.reply(200, model(), "application/octet-stream")
            if path in ("/", "/navigation"):
                content = (UI/"index.html").read_bytes().replace(
                    b"<!--NAVIGATION-->", (WEB/"lab/index.html").read_bytes())
                return self.reply(200, content, "text/html; charset=utf-8")
        except (ValueError, OSError, KeyError):
            return self.file_unavailable()
        return super().get(path)

    def file_unavailable(self):
        return self.json(404, {"error": "本地资源不可用"})


class Console(LocalServer):
    def __init__(self, port, handler=Handler, **options):
        super().__init__(port, handler, **options)

    def configure(self):
        self.navigation = MissionRunner()
        self.cleanup.callback(self.navigation.shutdown)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8766)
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
        threading.Thread(target=app.serve_forever,daemon=True).start()
        print(f"MuJoCo / Nav2 http://127.0.0.1:{app.server_port}/",flush=True)
        try:
            while not stop.exists():
                time.sleep(.2)
        except KeyboardInterrupt:
            pass
        finally:
            app.shutdown()
            stop.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)


if __name__=="__main__":
    main()
