"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
import time
import threading
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer, LoopbackHandler
from sensors.console import Center
from sensors.tasks import Tasks
from sensors.map_jobs import Maps
from sensors.collector import CACHE
from sensors.replay import recording, preview_cloud, CLOUD
from as2_platform import UI, WORKSPACE, assets, recent_recordings, sensor_page

FILES = WORKSPACE | assets(UI, "mapping.js mapping.css mapping.html capture.js task.js center.js "
                              "replay.js library.js data-center.css")


class Handler(LoopbackHandler):
    page_headers = {
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    }

    files = FILES
    reads = {
        "/library": lambda req: (200, recent_recordings(limit=None)),
        "/state": lambda req: (200, dict(req.server.center.snapshot(), task=req.server.tasks.state)),
        "/lowstate": lambda req: (200, req.server.center.bridge_lowstate()),
    }

    def reply(self, status, body=b"", kind="application/octet-stream", headers=None):
        cache = "no-cache" if kind == "text/javascript" else "no-store"
        super().reply(status, body, kind, headers, cache=cache)

    def json(self, status, obj):
        self.reply(
            status,
            json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(),
            "application/json",
        )

    def get(self, path):
        q = parse_qs(self.url.query)
        c = self.server.center
        if path == "/":
            replay = bool(q.get("replay"))
            return self.reply(200, sensor_page(replay), "text/html; charset=utf-8")
        if path.startswith("/walk/"):
            from walk import asset
            status, kind, body = asset(path)
            return self.reply(status, body, kind)
        if path == "/as2/model.bin":
            return self.reply(200, (UI / "as2/model.bin.gz").read_bytes(),
                              headers={"Content-Encoding": "gzip"})
        if path.startswith("/maps/"):
            maps = self.server.maps
            key = q.get("id", [""])[0]
            try:
                if path == "/maps/list":
                    return self.json(200, maps.catalog())
                if path == "/maps/status":
                    return self.json(200, maps.status())
                if path == "/maps/grid":
                    return self.json(200, maps.grid(key))
                if path == "/maps/cloud":
                    return self.reply(200, maps.cloud(key))
                if path == "/maps/export":
                    return self.reply(200, maps.export(key), "application/zip",
                                      {"Content-Disposition": 'attachment; filename="as2-map.zip"'})
            except (ValueError, OSError, KeyError, TypeError):
                return self.json(404, {"error": "本地地图不存在或格式无效"})
        if path == "/library/preview":
            try:
                xyz = preview_cloud(q.get("dataset", [""])[0])
            except (OSError, ValueError):
                return self.reply(404)
            except Exception:
                return self.reply(422)
            return self.reply(200 if xyz else 204, xyz)
        if path in ("/cloud", "/replay", "/replay-cloud"):
            if path == "/cloud":
                with c.state_lock:
                    item = c.cloud
                if not item or time.perf_counter() - item[2] > 3:
                    return self.reply(204)
                topic, n, _, values = item
            else:
                try:
                    meta, clouds = recording(q.get("dataset", [""])[0])
                    if path == "/replay":
                        return self.json(200, meta)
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
        if path == "/camera":
            with c.state_lock:
                frame = c.picture
            if frame and time.perf_counter() - frame[0] < 0.85:
                return self.reply(200, frame[1], "image/jpeg")
            return self.reply(204)
        if path == "/favicon.ico":
            return self.reply(204)
        self.reply(404)

    def do_POST(self):
        if not self.same_origin():
            return self.reply(403)
        try:
            self.connection.settimeout(2)
            data = self.json_body(1024)
            if self.path == "/task" and isinstance(data, dict):
                if data.get("action") == "start" and self.server.center.snapshot()["source"]:
                    raise ValueError("请先断开实时预览")
                return self.json(200, self.server.tasks.action(data))
            if self.path == "/maps/action" and isinstance(data, dict):
                try:
                    return self.json(200, self.server.maps.action(data))
                except OSError:
                    return self.json(500, {"error": "无法保存地图，请检查磁盘空间和目录权限"})
            if not isinstance(data, dict) or self.path not in {"/start", "/stop", "/select", "/record", "/finish"}:
                raise ValueError("未知操作")
            result = self.server.center.action(self.path[1:], data)
        except (TypeError, ValueError, TimeoutError) as exc:
            return self.json(400, {"error": str(exc)[:120]})
        return self.json(200, result)


class SensorServer(LocalServer):
    def configure(self, opts, task_host=None):
        self.tasks = Tasks(task_host, opts.get("wifi", {}).get("ip"))
        self.cleanup.callback(self.tasks.closed.set)
        self.center = Center(opts)
        self.cleanup.callback(self.center.stop)
        self.maps = Maps(self.center)
        self.cleanup.callback(self.maps.close)


def make_server(port, opts, task_host=None):
    return SensorServer(port, Handler, opts=opts, task_host=task_host)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--task-host", type=IPv4Address, default=IPv4Address("192.168.123.18"))
    p.add_argument("--wired", type=IPv4Address)
    p.add_argument("--onboard", action="store_true", help="Offer the preconfigured as2-edu SSH tunnel")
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
    if args.onboard:
        if not args.wired:
            p.error("--onboard requires a local Ethernet address")
        opts["onboard"] = dict(ip=str(args.wired), namespace="as2", kind="dds")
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
        if args.wifi and "rtc" in opts:
            opts["bridge"]["managed"] += ["--robot", opts["rtc"]["robot"]]
        elif not args.wifi:
            opts["bridge"]["managed"].append("--wired")
        if args.relay_topics:
            opts["bridge"]["managed"] += ["--topics", *args.relay_topics]
    with make_server(args.port, opts, args.task_host) as server:
        stopfile = CACHE / f"stop-{args.port}"
        stopfile.unlink(missing_ok=True)

        def watch():
            while not stopfile.exists():
                time.sleep(0.5)
            server.shutdown()

        threading.Thread(target=watch, daemon=True).start()
        if args.start:
            server.center.start(args.start)
        server.serve("AS2")


if __name__ == "__main__":
    main()
