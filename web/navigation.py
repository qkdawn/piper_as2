"""MuJoCo / Nav2 simulation console. Bound to loopback, no robot connections."""
import argparse
import gzip
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit
import uuid

from lab.mission import NavigationLab
from server import LocalHandler

WEB = Path(__file__).resolve().parent
CACHE = WEB.parent / ".cache"
UI = WEB / "navigation"
ASSETS = WEB / "sensors/ui"
THREE = CACHE / "sensors/assets/node_modules/three/build"
FILES = {"/":UI/"index.html", "/navigation":UI/"index.html", "/style.css":UI/"style.css",
         "/twin.js":ASSETS/"twin.js", "/scene.js":ASSETS/"scene.js",
         "/as2/rig.json":ASSETS/"as2/rig.json", "/as2/LICENSE":ASSETS/"as2/LICENSE"}
FILES.update({"/"+n:UI/n for n in ("app.js","map.js","world.js")})
FILES.update({"/"+n:THREE/n for n in ("three.module.min.js","three.core.min.js")})
MIME = {".html":"text/html; charset=utf-8", ".js":"text/javascript; charset=utf-8",
        ".css":"text/css; charset=utf-8", ".json":"application/json"}


class Handler(LocalHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        return self.navigation_get(self.server.lab, urlsplit(self.path).path)

    def navigation_get(self, lab, path):
        if not self.valid_host():
            return self.json(403,{})
        mission = lab.mission
        try:
            if path == "/api/state":
                return self.json(200,mission.snapshot())
            if path == "/api/replay":
                return self.json(200,mission.artifact("demo.json"))
            if path == "/as2/model.bin":
                data = gzip.decompress((ASSETS/"as2/model.bin.gz").read_bytes())
                return self.reply(200,"application/octet-stream",data)
            if path in FILES:
                f = FILES[path]
                if f == UI/"index.html":
                    content = f.read_bytes().replace(b"<!--NAVIGATION-->",(WEB/"lab/index.html").read_bytes())
                    return self.reply(200,MIME[".html"],content)
                return self.reply(200,MIME.get(f.suffix,"text/plain"),f.read_bytes())
        except (ValueError, OSError, KeyError):
            return self.json(404,{"error":"本地资源不可用"})
        return self.json(404,{})

    def do_POST(self):
        return self.navigation_post(self.server.lab)

    def navigation_post(self, lab):
        self.close_connection = True
        if (self.path!="/api/control" or not self.valid_host() or
                self.headers.get("Origin")!="http://"+self.headers["Host"]):
            return self.json(403,{})
        try:
            if (self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1
                    or self.headers.get_content_type()!="application/json"):
                raise ValueError
            n = int(self.headers["Content-Length"])
            if not 0<n<=2048:
                raise ValueError
            data = json.loads(self.rfile.read(n))
            if not isinstance(data,dict) or not isinstance(data.get("op"),str):
                raise ValueError
            response = lab.request(data)
        except (ValueError, TimeoutError, RecursionError):
            return self.json(400,{"error":"导航参数无效"})
        except OSError:
            return self.json(503,{"error":"无法启动仿真，请检查 WSL"})
        self.json(*response)


class Console(ThreadingHTTPServer):
    allow_reuse_address = os.name!="nt"

    def __init__(self, port):
        super().__init__(("127.0.0.1",port),Handler)
        self.allowed_hosts = {f"{host}:{self.server_port}" for host in ("127.0.0.1","localhost")}
        self.lab = NavigationLab(CACHE/"navigation"/"session.json")

    def server_close(self):
        if hasattr(self,"lab"):
            self.lab.close()
        super().server_close()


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
            app.lab.close()
            stop.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)


if __name__=="__main__":
    main()
