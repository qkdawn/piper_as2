"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys
import time
import threading
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer, LoopbackHandler
from as2_slam import PCD, read_map
from sensors.console import Center
from sensors.map_jobs import Maps
from sensors.collector import CACHE
from sensors.replay import recording, preview_cloud, CLOUD
from as2_platform import pcd_loader, UI, SENSOR_FILES, recent_recordings, sensor_page


class Handler(LoopbackHandler):
    page_headers = {
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    }

    files = SENSOR_FILES
    reads = {
        "/browser-info": lambda req: (200, dict(wifi=req.server.wifi, busy=bool(req.server.center.snapshot()["source"]))),
        "/library": lambda req: (200, recent_recordings(limit=None)),
        "/state": lambda req: (200, req.server.center.snapshot()),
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
        if path == "/browser-source":
            # Chrome may hide the selected candidate address. Only accept an
            # unambiguous UDP binding on the configured physical Wi-Fi interface.
            import psutil
            try:
                port = int(q["port"][0])
                addresses = {item.laddr.ip for item in psutil.net_connections(kind="udp4")
                             if item.laddr and item.laddr.port == port}
                ok = bool(self.server.wifi) and addresses == {self.server.wifi}
            except (KeyError, ValueError, OSError, psutil.Error):
                ok = False
            return self.json(200, {"wifi": self.server.wifi if ok else ""})
        if path == "/PCDLoader.js":
            return self.reply(200, pcd_loader(), "text/javascript")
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
                if PCD.fullmatch(key) and path in ("/maps/cloud", "/maps/export"):
                    raw = read_map(maps.folder, key)
                    if path == "/maps/cloud":
                        return self.reply(200, raw, "application/vnd.pointcloud.pcd")
                    return self.reply(200, raw, headers={"Content-Disposition":
                                      f'attachment; filename="AS2-{key[4:16]}.pcd"'})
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
        if path == "/favicon.ico":
            return self.reply(204)
        self.reply(404)

    def do_POST(self):
        if not self.same_origin():
            return self.reply(403)
        try:
            self.connection.settimeout(2)
            data = self.json_body(512 * 1024 if self.path == "/rtc" else 1024)
            if self.path == "/slam" and isinstance(data, dict):
                client = HTTPConnection("127.0.0.1", 8765, timeout=2)
                try:
                    client.request("POST", "/sensors/slam", json.dumps(data),
                                   {"Content-Type":"application/json", "Origin":"http://127.0.0.1:8765"})
                    response = client.getresponse()
                    return self.json(response.status, json.loads(response.read()))
                except (OSError, HTTPException, ValueError):
                    return self.json(503, {"error":"无法访问本机真机控制服务"})
                finally:
                    client.close()
            if self.path == "/maps/action" and isinstance(data, dict):
                try:
                    return self.json(200, self.server.maps.action(data))
                except OSError:
                    return self.json(500, {"error": "无法保存地图，请检查磁盘空间和目录权限"})
            if not isinstance(data, dict) or self.path not in {"/rtc", "/start", "/stop", "/select", "/record", "/finish"}:
                raise ValueError("未知操作")
            result = self.server.center.action(self.path[1:], data)
        except (TypeError, ValueError, TimeoutError) as exc:
            return self.json(400, {"error": str(exc)[:120]})
        return self.json(200, result)


class SensorServer(LocalServer):
    def configure(self, opts):
        self.wifi = opts.get("wifi", {}).get("ip", "")
        self.center = Center(opts)
        self.cleanup.callback(self.center.stop)
        self.maps = Maps(self.center)
        self.cleanup.callback(self.maps.close)


def make_server(port, opts):
    return SensorServer(port, Handler, opts=opts)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--wired", type=IPv4Address)
    p.add_argument("--wifi", type=IPv4Address)
    p.add_argument("--robot", type=IPv4Address)
    p.add_argument("--trace", type=Path, default=CACHE / "jetson-current.txt")
    p.add_argument("--peer", action="append", default=[])
    p.add_argument("--domain", type=int, default=0)
    p.add_argument("--port", type=int, default=8780)
    p.add_argument("--start", choices=["wired", "wifi", "rtc"])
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
    with make_server(args.port, opts) as server:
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
