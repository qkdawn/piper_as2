"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
from ipaddress import IPv4Address
from pathlib import Path
import sys
import time

from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer, json_body, loopback
from as2_slam import PCD, read_map
from sensors.console import Center
from sensors.map_jobs import Maps
from sensors.collector import CACHE
from sensors.replay import recording, preview_cloud, CLOUD
from as2_platform import (UI, SENSOR_FILES, SENSOR_HEADERS, SENSOR_READS, SENSOR_WRITES,
                          recent_recordings, sensor_view)

BINARY = "application/octet-stream"


def query(request, key):
    # Preserve the original first non-empty value for repeated parameters.
    return next(filter(None, request.query_params.getlist(key)), "")


def browser_source(request):
    """Only accept an unambiguous UDP binding on the configured Wi-Fi interface."""
    import psutil
    wifi = request.app.state.server.wifi
    try:
        port = int(query(request, "port"))
        addresses = {item.laddr.ip for item in psutil.net_connections(kind="udp4")
                     if item.laddr and item.laddr.port == port}
    except (ValueError, OSError, psutil.Error):
        addresses = set()
    return JSONResponse({"wifi": wifi if addresses == {wifi} else ""})


def map_data(request):
    maps = request.app.state.server.maps
    path, key = request.url.path, query(request, "id")
    try:
        if path == "/maps/list":
            return JSONResponse(maps.catalog())
        if path == "/maps/status":
            return JSONResponse(maps.status())
        if path == "/maps/grid":
            return JSONResponse(maps.grid(key))
        if PCD.fullmatch(key):
            raw = read_map(maps.folder, key)
            if path == "/maps/cloud":
                return Response(raw, media_type="application/vnd.pointcloud.pcd")
            return Response(raw, media_type=BINARY, headers={"Content-Disposition":
                            f'attachment; filename="AS2-{key[4:16]}.pcd"'})
        if path == "/maps/cloud":
            return Response(maps.cloud(key), media_type=BINARY)
        return Response(maps.export(key), media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="as2-map.zip"'})
    except (ValueError, OSError, KeyError, TypeError):
        return JSONResponse({"error": "本地地图不存在或格式无效"}, 404)


def preview(request):
    try:
        xyz = preview_cloud(query(request, "dataset"))
    except (OSError, ValueError):
        return Response(status_code=404)
    except Exception:
        return Response(status_code=422)
    return Response(xyz, 200 if xyz else 204, media_type=BINARY)


def cloud(request):
    if request.url.path == "/cloud":
        center = request.app.state.server.center
        with center.state_lock:
            item = center.cloud
        if not item or time.perf_counter() - item[2] > 3:
            return Response(status_code=204)
        topic, n, _, values = item
    else:
        try:
            meta, clouds = recording(query(request, "dataset"))
            if request.url.path == "/replay":
                return JSONResponse(meta)
            n = int(query(request, "frame") or "0")
            if not 1 <= n <= len(clouds):
                return Response(status_code=404)
            topic, values = CLOUD, clouds[n - 1]
        except ValueError as exc:
            return JSONResponse({"error": str(exc)[:100]}, 400)
        except Exception:
            return JSONResponse({"error": "录包解析失败，请检查文件完整性"}, 422)
    if query(request, "seen") == str(n):
        return Response(status_code=304)
    step = 1 if query(request, "raw") == "1" else max(1, (len(values) + 19999) // 20000)
    return Response(values[::step].tobytes(), media_type=BINARY, headers={
        "X-Topic": topic, "X-Sequence": str(n), "X-Columns": str(values.shape[1]),
        "X-Valid-Points": str(len(values)),
    })


def action(request):
    server, path = request.app.state.server, request.url.path
    try:
        data = json_body(request)
        if not isinstance(data, dict):
            raise ValueError("未知操作")
        if path == "/slam":
            try:
                status, _, body = loopback(8765, "/sensors/slam", data)
                return Response(body, status, media_type="application/json")
            except OSError:
                return JSONResponse({"error": "无法访问本机真机控制服务"}, 503)
        if path == "/maps/action":
            try:
                return JSONResponse(server.maps.action(data))
            except OSError:
                return JSONResponse({"error": "无法保存地图，请检查磁盘空间和目录权限"}, 500)
        return JSONResponse(server.center.action(path[1:], data))
    except (TypeError, ValueError, TimeoutError) as exc:
        return JSONResponse({"error": str(exc)[:120]}, 400)


def browser_info(request):
    server = request.app.state.server
    return JSONResponse(dict(wifi=server.wifi, busy=bool(server.center.snapshot()["source"])))


def view(request):
    return sensor_view(request, request.url.path, standalone=True)


class SensorServer(LocalServer):
    def configure(self, opts, workspace=False):
        self.workspace = workspace
        self.wifi = opts.get("wifi", {}).get("ip", "")
        self.center = Center(opts)
        self.cleanup.callback(self.center.stop)
        self.maps = Maps(self.center)
        self.cleanup.callback(self.maps.close)


def make_server(port, opts, *, workspace=False):
    reads = {
        "/state": lambda req: JSONResponse(req.app.state.server.center.snapshot()),
        "/library": lambda req: JSONResponse(recent_recordings(limit=None)),
        "/library/preview": preview,
    }
    routes = [
        Route("/api/ui", lambda _: JSONResponse({"entry": "sensors"})),
        Route("/browser-info", browser_info), Route("/browser-source", browser_source),
        Route("/as2/model.bin", lambda req: FileResponse(UI / "as2/model.bin.gz", media_type=BINARY,
                                                       headers={"Content-Encoding": "gzip"})),
        Route("/favicon.ico", lambda req: Response(status_code=204)),
        *(Route(path, view) for path in ("/", "/walk/{asset:path}")),
        *(Route(path, reads.get(path, map_data if path.startswith("/maps/") else cloud)) for path in SENSOR_READS),
        *(Route(path, action, methods=["POST"]) for path in (*SENSOR_WRITES, "/slam")),
    ]
    return SensorServer(port, routes, files=SENSOR_FILES, headers=SENSOR_HEADERS, opts=opts, workspace=workspace)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", action="store_true", help="Open bookmarks in the main dashboard")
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
    with make_server(args.port, opts, workspace=args.workspace) as server:
        stopfile = CACHE / f"stop-{args.port}"
        stopfile.unlink(missing_ok=True)

        if args.start:
            server.center.start(args.start)
        server.serve("AS2", stop_file=stopfile)


if __name__ == "__main__":
    main()
