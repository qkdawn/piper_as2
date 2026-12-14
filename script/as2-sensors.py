"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
import re
import shutil
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
import time
import threading
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalHTTP
from sensors.console import Center
from sensors.map_jobs import Maps
from sensors.collector import CACHE
from sensors.schema import root
from sensors.replay import recording, preview_cloud, CLOUD, cloud_frame
from sensors.assets import Library
from resource_store import roots, job_list, read_frames
from as2_platform import sensor_page, WEB

STATIC = root / "web/sensors/ui"
import three_assets
FILES = {
    **{"/"+name+".js": (STATIC/(name+".js"), "text/javascript")
       for name in ("api", "timeline", "review", "manage", "sim-review", "mapping", "capture",
                    "center", "replay", "library", "scene", "twin")},
    **{"/"+name+".js": (WEB/"navigation"/(name+".js"), "text/javascript") for name in ("world", "gait")},
    **{"/"+name+".css": (STATIC/(name+".css"), "text/css") for name in ("style", "mapping", "data-center")},
    "/workspace.css": (WEB / "workspace.css", "text/css"),
    "/workspace.js": (WEB / "workspace.js", "text/javascript"),
    "/platform.css": (WEB / "platform.css", "text/css"),
    "/mapping.html": (STATIC / "mapping.html", "text/html"),
    "/as2/rig.json": (STATIC / "as2/rig.json", "application/json"),
    "/as2/LICENSE": (STATIC / "as2/LICENSE", "text/plain"),
}


class Handler(LocalHTTP):
    request_timeout = None
    page_headers = {
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    }

    def log_message(self, *args):
        pass

    def send_data(self, status, body=b"", kind="application/octet-stream", headers=None):
        cache = "no-cache" if kind == "text/javascript" else "no-store"
        self.reply(status, kind, body, headers, cache)

    def json(self, status, obj):
        self.send_data(
            status,
            json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(),
            "application/json",
        )

    def do_GET(self):
        if not self.valid_host():
            return self.send_data(403)
        url = urlsplit(self.path)
        c = self.server.center
        if url.path == "/":
            replay = bool(parse_qs(url.query).get("replay"))
            return self.send_data(200, sensor_page(replay), "text/html; charset=utf-8")
        if url.path.startswith("/walk/"):
            from walk import asset
            status, kind, body = asset(url.path)
            return self.send_data(status, body, kind)
        if url.path == "/as2/model.bin":
            return self.send_data(200, (STATIC / "as2/model.bin.gz").read_bytes(),
                              headers={"Content-Encoding": "gzip"})
        if url.path in three_assets.MODULES:
            return self.send_data(200, three_assets.module(url.path), "text/javascript")
        if url.path in FILES:
            path, kind = FILES[url.path]
            if path.exists():
                return self.send_data(200, path.read_bytes(), kind + "; charset=utf-8")
        if url.path.startswith("/resources") or url.path == "/simulation/read":
            q = parse_qs(url.query)
            key = q.get("id", [""])[0]
            try:
                if url.path == "/resources":
                    return self.json(200, self.server.library.listing())
                if url.path == "/resources/tasks":
                    return self.json(200, job_list())
                if url.path == "/simulation/read":
                    return self.json(200, read_frames(key,float(q.get("at",["0"])[0])))
                if url.path == "/resources/download" and re.fullmatch("[a-f0-9]{32}",key):
                    for base in roots():
                        file = base / "exports" / (key+".zip")
                        if file.is_file() and file.resolve()==file and key not in self.server.library.active:
                            with file.open("rb") as src:
                                self.send_response(200)
                                self.send_header("Content-Type","application/zip")
                                self.send_header("Content-Length",str(file.stat().st_size))
                                self.send_header("Content-Disposition",'attachment; filename="as2-'+key[:8]+'.zip"')
                                self.send_header("Cache-Control","no-store")
                                self.end_headers()
                                try:
                                    shutil.copyfileobj(src,self.wfile,1024*1024)
                                except ConnectionError:
                                    pass
                                return
                return self.json(404,{"error":"资源不可用"})
            except (ValueError, KeyError, OSError, TypeError):
                return self.json(400,{"error":"本地资源读取失败"})
        if url.path.startswith("/maps/"):
            maps = self.server.maps
            key = parse_qs(url.query).get("id", [""])[0]
            try:
                if url.path == "/maps/list":
                    return self.json(200, maps.catalog())
                if url.path == "/maps/status":
                    return self.json(200, maps.status())
                if url.path == "/maps/grid":
                    return self.json(200, maps.grid(key))
                if url.path == "/maps/cloud":
                    return self.send_data(200, maps.cloud(key))
                if url.path == "/maps/export":
                    return self.send_data(200, maps.export(key), "application/zip",
                                      {"Content-Disposition": 'attachment; filename="as2-map.zip"'})
            except (ValueError, OSError, KeyError, TypeError):
                return self.json(404, {"error": "本地地图不存在或格式无效"})
        if url.path == "/library":
            items=self.server.library.listing()["items"]
            return self.json(200, sorted([dict(name=r["id"],title=r["name"],count=r["count"],seconds=r["seconds"])
                for r in items if r["type"]=="bag" and not r["deleted"]],key=lambda x:x["name"],reverse=True))
        if url.path == "/library/preview":
            try:
                xyz = preview_cloud(parse_qs(url.query).get("dataset", [""])[0])
            except (OSError, ValueError):
                return self.send_data(404)
            except Exception:
                return self.send_data(422)
            return self.send_data(200 if xyz else 204, xyz)
        if url.path == "/task-status":
            task = self.server.maps.status()
            with c.state_lock:
                state = c.state.copy()
            rec = c.recorder.detail.copy()
            return self.json(200, dict(
                phase=task["phase"], mode=task.get("mode"), stage=task.get("stage"), frames=task.get("frames", 0),
                capture=state["status"], recording=rec["recording"], dropped=rec.get("dropped", 0),
                error=rec.get("error") or state.get("error") or task.get("message", "")))
        if url.path == "/state":
            return self.json(200, c.snapshot())
        if url.path == "/lowstate":
            return self.json(200, c.bridge_lowstate())
        if url.path in ("/cloud", "/replay", "/replay-cloud"):
            q = parse_qs(url.query)
            if url.path == "/cloud":
                with c.state_lock:
                    item = c.cloud
                if not item or time.perf_counter() - item[2] > 3:
                    return self.send_data(204)
                topic, n, _, values = item
            else:
                try:
                    name = q.get("dataset", [""])[0]
                    if url.path == "/replay":
                        meta, _ = recording(name, int(q.get("at", ["0"])[0]), False)
                        return self.json(200, meta)
                    n = int(q.get("frame", ["0"])[0])
                    topic, values = CLOUD, cloud_frame(name,n)
                except ValueError as exc:
                    return self.json(400, {"error": str(exc)[:100]})
                except Exception:
                    return self.json(422, {"error": "录包解析失败，请检查文件完整性"})
            if q.get("seen", [""])[0] == str(n):
                return self.send_data(304)
            step = 1 if q.get("raw", [""])[0] == "1" else max(1, (len(values) + 19999) // 20000)
            return self.send_data(
                200,
                values[::step].tobytes(),
                headers={
                    "X-Topic": topic,
                    "X-Sequence": n,
                    "X-Columns": values.shape[1],
                    "X-Valid-Points": len(values),
                },
            )
        if url.path == "/camera":
            with c.state_lock:
                frame = c.picture
            if frame and time.perf_counter() - frame[0] < 0.85:
                return self.send_data(200, frame[1], "image/jpeg")
            return self.send_data(204)
        if url.path == "/favicon.ico":
            return self.send_data(204)
        self.send_data(404)

    def do_POST(self):
        if not self.valid_origin():
            return self.send_data(403)
        try:
            length = self.content_length()
            url = urlsplit(self.path)
            if "Content-Length" not in self.headers:
                raise ValueError("请求长度无效")
            if url.path=="/resources/upload" and length>0:
                self.connection.settimeout(60)
                q=parse_qs(url.query)
                return self.json(200,self.server.library.upload(q["id"][0],q["name"][0],length,self.rfile))
            limit = 1024**2 if self.path == "/resources" else 1024
            if not 1 <= length <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError("需要本机 JSON 请求")
            if self.path != "/resources":
                self.connection.settimeout(2)
            data = json.loads(self.control_body(limit))
            if self.path == "/resources":
                return self.json(200, self.server.library.action(data))
            if self.path == "/maps/action" and isinstance(data, dict):
                try:
                    return self.json(200, self.server.maps.action(data))
                except OSError:
                    return self.json(500, {"error": "无法保存地图，请检查磁盘空间和目录权限"})
            if not isinstance(data, dict) or self.path not in [
                "/start",
                "/stop",
                "/select",
                "/record",
                "/finish",
            ]:
                raise ValueError("未知操作")
            result = self.server.center.action(self.path[1:], data)
        except (KeyError,OSError,AttributeError):
            return self.json(400,{"error":"资源状态或文件路径无效"})
        except (TypeError, ValueError, TimeoutError) as exc:
            return self.json(400, {"error": str(exc)[:120]})
        return self.json(200, result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--wired", type=IPv4Address)
    p.add_argument("--wifi", type=IPv4Address)
    p.add_argument("--robot", type=IPv4Address)
    p.add_argument("--trace", type=Path, default=CACHE / "jetson-current.txt")
    p.add_argument("--peer", action="append", default=[])
    p.add_argument("--bridge", type=IPv4Address, help="Explicitly trusted local Zenoh endpoint, port 7447")
    p.add_argument("--bridge-port", type=int, default=7447)
    p.add_argument("--namespace", default="as2")
    p.add_argument("--mapping", choices=["dds", "ros2dds"], default="dds")
    p.add_argument(
        "--manage-relay",
        action="store_true",
        help="Start and stop a private local bridge with each bridge session",
    )
    p.add_argument("--relay-topics", nargs="+", help="Exact upstream whitelist subset for managed mode")
    p.add_argument("--domain", type=int, default=0)
    p.add_argument("--port", type=int, default=8780)
    p.add_argument("--start", choices=["wired", "wifi", "rtc", "bridge"])
    args = p.parse_args()
    opts = {}
    if args.wired:
        opts["wired"] = dict(ip=str(args.wired), domain=args.domain, mode="multicast")
    if args.wifi:
        opts["wifi"] = dict(
            ip=str(args.wifi),
            domain=args.domain,
            mode="peer",
            trace=args.trace if args.trace.exists() else None,
            peers=args.peer,
        )
    if args.robot and args.robot.is_private:
        opts["rtc"] = dict(robot=str(args.robot))
    if args.bridge and args.bridge.is_private and 1 <= args.bridge_port <= 65535:
        opts["bridge"] = dict(
            endpoint=f"tcp/{args.bridge}:{args.bridge_port}", namespace=args.namespace, kind=args.mapping
        )
    if args.manage_relay:
        if (
            not (args.wifi or args.wired)
            or args.namespace != "as2"
            or args.bridge_port != 7447
            or str(args.bridge) != "127.0.0.1"
        ):
            p.error("Managed relay requires --wifi or --wired, default namespace and --bridge 127.0.0.1")
        opts["bridge"]["managed"] = [
            "--ip",
            str(args.wifi or args.wired),
            "--domain",
            str(args.domain),
            "--trace",
            str(args.trace),
            "--kind",
            args.mapping,
        ]
        if not args.wifi:
            opts["bridge"]["managed"].append("--wired")
        if args.relay_topics:
            opts["bridge"]["managed"] += ["--topics", *args.relay_topics]
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        stopfile = CACHE / f"stop-{args.port}"
        stopfile.unlink(missing_ok=True)

        def watch():
            while not stopfile.exists():
                time.sleep(0.5)
            server.shutdown()

        threading.Thread(target=watch, daemon=True).start()
        server.center = Center(opts)
        server.maps = Maps(server.center)
        server.library = Library(server.maps)
        if args.start:
            server.center.start(args.start)
        print(f"AS2 http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.maps.close()
            server.center.stop()


if __name__ == "__main__":
    main()
