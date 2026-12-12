"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
import time
import threading
from urllib.parse import urlsplit, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.console import Center
from sensors.collector import CACHE
from sensors.schema import root
from sensors.replay import recording, CLOUD
from as2_snapshots import body_snapshots
from as2_platform import sensor_page, WEB

STATIC = root / "web/sensors/ui"
THREE = CACHE / "assets/node_modules/three/build"
FILES = {
    "/platform.css": (WEB / "platform.css", "text/css"),
    "/style.css": (STATIC / "style.css", "text/css"),
    "/center.js": (STATIC / "center.js", "text/javascript"),
    "/replay.js": (STATIC / "replay.js", "text/javascript"),
    "/scene.js": (STATIC / "scene.js", "text/javascript"),
    "/twin.js": (STATIC / "twin.js", "text/javascript"),
    "/as2/rig.json": (STATIC / "as2/rig.json", "application/json"),
    "/as2/LICENSE": (STATIC / "as2/LICENSE", "text/plain"),
    "/three.module.min.js": (THREE / "three.module.min.js", "text/javascript"),
    "/three.core.min.js": (THREE / "three.core.min.js", "text/javascript"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", kind="application/octet-stream", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if kind != "text/javascript" else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        for k, v in (headers or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json(self, status, obj):
        self.reply(
            status,
            json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(),
            "application/json",
        )

    def valid(self):
        return self.headers.get("Host") in (
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        )

    def do_GET(self):
        if not self.valid():
            return self.reply(403)
        url = urlsplit(self.path)
        c = self.server.center
        if url.path == "/":
            offline = getattr(self.server, "replay_only", False)
            replay = bool(parse_qs(url.query).get("replay"))
            if offline and not replay:
                return self.reply(302, headers={"Location": "/?replay=latest"})
            return self.reply(200, sensor_page(replay, offline), "text/html; charset=utf-8")
        if url.path == "/as2/model.bin":
            return self.reply(200, (STATIC / "as2/model.bin.gz").read_bytes(),
                              headers={"Content-Encoding": "gzip"})
        if url.path in FILES:
            path, kind = FILES[url.path]
            if path.exists():
                return self.reply(200, path.read_bytes(), kind + "; charset=utf-8")
        if url.path == "/state":
            return self.json(200, c.snapshot())
        if url.path in ("/cloud", "/replay", "/replay-cloud"):
            q = parse_qs(url.query)
            if url.path == "/cloud":
                with c.state_lock:
                    item = c.cloud
                if not item or time.perf_counter() - item[2] > 3:
                    return self.reply(204)
                topic, n, _, values = item
            else:
                try:
                    meta, clouds = recording(q.get("dataset", [""])[0])
                    if url.path == "/replay":
                        snapshots = body_snapshots()
                        original = next((s for s in snapshots if s["file"] == "wifi-live.json"), None)
                        return self.json(200, dict(meta, body=original, snapshots=snapshots))
                    n = int(q.get("frame", ["0"])[0])
                    if not 1 <= n <= len(clouds):
                        return self.reply(404)
                    topic, values = CLOUD, clouds[n - 1]
                except ValueError as exc:
                    return self.json(400, {"error": str(exc)[:100]})
                except Exception:
                    return self.json(422, {"error": "录包解析失败，请检查文件完整性"})
            if q.get("seen", [""])[0] == str(n):
                return self.reply(304)
            step = 1 if q.get("raw", [""])[0] == "1" else max(1, (len(values) + 19999) // 20000)
            return self.reply(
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
                return self.reply(200, frame[1], "image/jpeg")
            return self.reply(204)
        if url.path == "/favicon.ico":
            return self.reply(204)
        self.reply(404)

    def do_POST(self):
        if getattr(self.server, "replay_only", False):
            self.close_connection = True
            return self.json(403, {"error": "仅限回放"})
        if not self.valid() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.reply(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if (
                self.headers.get("Transfer-Encoding")
                or not 1 <= length <= 1024
                or self.headers.get_content_type() != "application/json"
            ):
                raise ValueError("需要本机 JSON 请求")
            self.connection.settimeout(2)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict) or self.path not in [
                "/start",
                "/stop",
                "/select",
                "/record",
                "/finish",
            ]:
                raise ValueError("未知操作")
            result = self.server.center.action(self.path[1:], data)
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
    p.add_argument("--replay-only", action="store_true", help="Disable acquisition and block all writes")
    p.add_argument("--start", choices=["wired", "wifi", "rtc", "bridge"])
    args = p.parse_args()
    if args.replay_only and (args.start or args.wired or args.wifi or args.robot or args.bridge or args.manage_relay):
        p.error("Replay-only mode does not accept live sources")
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
        server.replay_only = args.replay_only
        stopfile = CACHE / f"stop-{args.port}"
        stopfile.unlink(missing_ok=True)

        def watch():
            while not stopfile.exists():
                time.sleep(0.5)
            server.shutdown()

        threading.Thread(target=watch, daemon=True).start()
        server.center = Center(opts)
        if args.start:
            server.center.start(args.start)
        print(f"AS2 http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.center.stop()


if __name__ == "__main__":
    main()
