"""Loopback-only Web dashboard for AS2 data acquisition."""

import argparse
import re
from anyio import from_thread
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, Literal
import sys
import time

from pydantic import Field, StrictBool, TypeAdapter, ValidationError
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from typing_extensions import NotRequired, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from local_http import LocalServer, json_body
from runtime_config import SENSOR_PORT, SENSOR_CACHE as CACHE
from as2_slam import PCD, open_map
from sensors.console import Center
from sensors.map_jobs import Maps
from resource_store import job_list, roots, read_frames
from sensors.assets import Library
from sensors.replay import cloud_frame, recording, preview_cloud, CLOUD
from as2_platform import UI, SENSOR_FILES, SENSOR_HEADERS, sensor_view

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


class MapDownload(StreamingResponse):
    """Keep the verified file open through the last chunk, including cancellation."""
    def __init__(self, stream, mime, name=None):
        self.stream = stream
        headers = {"Content-Length": str(stream.seek(0, 2))}
        stream.seek(0)
        if name:
            headers["Content-Disposition"] = f'attachment; filename="{name}"'
        super().__init__(iter(lambda: stream.read(256 * 1024), b""), media_type=mime, headers=headers)

    async def __call__(self, scope, receive, send):
        with self.stream:
            await super().__call__(scope, receive, send)


def map_cloud(maps, key):
    if PCD.fullmatch(key):
        return MapDownload(open_map(maps.folder, key), "application/vnd.pointcloud.pcd")
    return Response(maps.cloud(key), media_type=BINARY)


def export(maps, key):
    if PCD.fullmatch(key):
        return MapDownload(open_map(maps.folder, key), BINARY, f"AS2-{key[4:16]}.pcd")
    stream = TemporaryFile()
    try:
        maps.export(key, stream)
        return MapDownload(stream, "application/zip", "as2-map.zip")
    except BaseException:
        stream.close()
        raise


def map_read(endpoint):
    def read(request):
        try:
            return endpoint(request.app.state.server.maps, query(request, "id"))
        except (ValueError, OSError, KeyError, TypeError):
            return JSONResponse({"error": "本地地图不存在或格式无效"}, 404)
    return read


def preview(request):
    try:
        xyz = preview_cloud(query(request, "dataset"))
    except (OSError, ValueError):
        return Response(status_code=404)
    except Exception:
        return Response(status_code=422)
    return Response(xyz, 200 if xyz else 204, media_type=BINARY)


def cloud(request):
    center = request.app.state.server.center
    with center.state_lock:
        item = center.cloud
    if not item or time.perf_counter() - item[2] > 3:
        return Response(status_code=204)
    topic, number, _, values = item
    if query(request, "seen") == str(number):
        return Response(status_code=304)
    return points(request, topic, number, values)


def replay(request, *, frame=False):
    try:
        name = query(request, "dataset")
        if not frame:
            meta, _ = recording(name, int(query(request, "at") or 0), False)
            return JSONResponse(meta)
        number = int(query(request, "frame") or "0")
        if query(request, "seen") == str(number):
            return Response(status_code=304)
        return points(request, CLOUD, number, cloud_frame(name, number))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)[:100]}, 400)
    except Exception:
        return JSONResponse({"error": "录包解析失败，请检查文件完整性"}, 422)


def points(request, topic, n, values):
    step = 1 if query(request, "raw") == "1" else max(1, (len(values) + 19999) // 20000)
    view = values[::step]
    binary = memoryview(view).cast("B") if view.size and view.flags.c_contiguous else view.tobytes()
    return Response(binary, media_type=BINARY, headers={
        "X-Topic": topic, "X-Sequence": str(n), "X-Columns": str(values.shape[1]),
        "X-Valid-Points": str(len(values)),
    })


def resources(request):
    server = request.app.state.server
    path, key = request.url.path, query(request, "id")
    try:
        if path == "/resources":
            return JSONResponse(server.library.listing())
        if path == "/library":
            items = server.library.listing()["items"]
            bags = [dict(name=r["id"], title=r["name"], count=r["count"], seconds=r["seconds"])
                    for r in items if r["type"] == "bag" and not r["deleted"]]
            return JSONResponse(sorted(bags, key=lambda row: row["name"], reverse=True))
        if path == "/resources/tasks":
            return JSONResponse(job_list())
        if path == "/simulation/read":
            return JSONResponse(read_frames(key, float(query(request, "at") or 0)))
        if re.fullmatch("[a-f0-9]{32}", key) and key not in server.library.active:
            for root in roots():
                file = root / "exports" / (key + ".zip")
                if file.is_file() and file.resolve() == file:
                    return FileResponse(file, filename=f"as2-{key[:8]}.zip")
        return JSONResponse({"error": "资源不可用"}, 404)
    except (ValueError, KeyError, OSError, TypeError):
        return JSONResponse({"error": "本地资源读取失败"}, 400)


def task_status(request):
    server = request.app.state.server
    task = server.maps.status()
    state = server.center.snapshot()
    rec = state["record"]
    return JSONResponse(dict(phase=task["phase"], mode=task.get("mode"), stage=task.get("stage"),
                             frames=task.get("frames", 0), capture=state["status"],
                             recording=rec["recording"], dropped=rec.get("dropped", 0),
                             error=rec.get("error") or state.get("error") or task.get("message", "")))


class Upload:
    """Read ASGI chunks on demand from the synchronous library worker."""
    def __init__(self, request):
        self.stream = request.stream()
        self.buffer = b""

    def read(self, size):
        if not self.buffer:
            self.buffer = from_thread.run(self.stream.__anext__)
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data


def upload(request):
    try:
        server = request.app.state.server
        return JSONResponse(server.library.upload(query(request, "id"), query(request, "name"),
                                                  int(request.headers["content-length"]), Upload(request)))
    except (TypeError, ValueError, KeyError, OSError) as exc:
        return JSONResponse({"error": str(exc)[:120]}, 400)


class Start(TypedDict):
    source: str
    owner: NotRequired[str]
    body_only: NotRequired[StrictBool]


class Stop(TypedDict):
    owner: NotRequired[str]


Frame = tuple[str, Annotated[float, Field(ge=0, le=2000)], dict]


class BrowserFrames(TypedDict):
    owner: str
    frames: Annotated[list[Frame], Field(max_length=128)]
    robot: NotRequired[str]
    local: NotRequired[str]


class Selection(TypedDict):
    topic: str
    enabled: StrictBool


class Record(TypedDict):
    topics: NotRequired[list[str]]


class MapAction(TypedDict):
    op: Literal["start", "stop", "save", "discard"]
    id: NotRequired[str]
    dataset: NotRequired[str]
    mode: NotRequired[str]
    resolution: NotRequired[float]
    name: NotRequired[str]
    source: NotRequired[str]
    seconds: NotRequired[int]
    retry: NotRequired[StrictBool]
    parent: NotRequired[str]


def capture(operation):
    def submit(server, data):
        with server.center.control:
            operation(server.center, **data)
        return server.center.snapshot()
    return submit


def standalone_slam(server, data):
    # The browser session and Orin commands belong exclusively to the dashboard.
    return dict(phase="offline", error="请先在真机控制页连接 AS2")


def write(path, schema, operation, invalid="未知操作", storage_error="无法保存数据，请检查磁盘空间和目录权限"):
    adapter = TypeAdapter(schema)

    def submit(request):
        try:
            return JSONResponse(operation(request.app.state.server, json_body(request, adapter)))
        except (ValidationError, KeyError, TypeError):
            return JSONResponse({"error": invalid}, 400)
        except (ValueError, TimeoutError) as exc:
            return JSONResponse({"error": str(exc)[:120]}, 400)
        except OSError:
            return JSONResponse({"error": storage_error}, 500)

    return Route(path, submit, methods=["POST"])


def view(request):
    return sensor_view(request, request.url.path, standalone=True)


def browser_info(request):
    server = request.app.state.server
    with server.center.state_lock:
        busy = bool(server.center.state["source"])
    return JSONResponse(dict(wifi=server.wifi, busy=busy))


class SensorServer(LocalServer):
    def configure(self, opts, workspace=False):
        self.workspace = workspace
        self.wifi = opts.get("wifi", {}).get("ip", "")
        self.center = Center(opts)
        self.cleanup.callback(self.center.stop)
        self.maps = Maps(self.center)
        self.cleanup.callback(self.maps.close)
        self.library = Library(self.maps)
        self.cleanup.callback(self.library.pool.shutdown)


def make_server(port, opts, *, workspace=False):
    routes = [
        Route("/api/ui", lambda _: JSONResponse({"entry": "sensors"})),
        Route("/browser-info", browser_info), Route("/browser-source", browser_source),
        Route("/as2/model.bin", lambda req: FileResponse(UI / "as2/model.bin.gz", media_type=BINARY,
                                                       headers={"Content-Encoding": "gzip"})),
        Route("/favicon.ico", lambda req: Response(status_code=204)),
        *(Route(path, view) for path in ("/", "/walk/{asset:path}")),
        *(Route(path, resources) for path in ("/library", "/resources", "/simulation/read",
                                              "/resources/tasks", "/resources/download")),
        Route("/task-status", task_status),
        Route("/lowstate", lambda req: JSONResponse(req.app.state.server.center.bridge_lowstate())),
        Route("/resources/upload", upload, methods=["POST"]),
        write("/resources", dict, lambda server, data: server.library.action(data)),
        Route("/state", lambda req: JSONResponse(req.app.state.server.center.snapshot())),
        Route("/library/preview", preview),
        Route("/cloud", cloud),
        Route("/replay", replay),
        Route("/replay-cloud", lambda req: replay(req, frame=True)),
        Route("/maps/list", map_read(lambda maps, _: JSONResponse(maps.catalog()))),
        Route("/maps/status", map_read(lambda maps, _: JSONResponse(maps.status()))),
        Route("/maps/grid", map_read(lambda maps, key: JSONResponse(maps.grid(key)))),
        Route("/maps/cloud", map_read(map_cloud)),
        Route("/maps/export", map_read(export)),
        write("/start", Start, capture(Center.start), "未配置此来源"),
        write("/stop", Stop, capture(Center.stop), "采集会话已变更"),
        write("/rtc", BrowserFrames, capture(Center.rtc), "无效的传感器数据"),
        write("/select", Selection, capture(Center.select), "订阅参数无效"),
        write("/record", Record, capture(Center.record), "请先订阅有数据的标准 ROS 2 话题"),
        write("/finish", TypedDict("Finish", {}), capture(Center.finish)),
        write("/maps/action", MapAction, lambda server, data: server.maps.action(data),
              "当前任务不支持此操作", "无法保存地图，请检查磁盘空间和目录权限"),
        write("/slam", dict, standalone_slam),
    ]
    return SensorServer(port, routes, files=SENSOR_FILES, headers=SENSOR_HEADERS, opts=opts, workspace=workspace)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--workspace", action="store_true", help="Open bookmarks in the main dashboard")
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
    p.add_argument("--port", type=int, default=SENSOR_PORT)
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
    with make_server(args.port, opts, workspace=args.workspace) as server:
        stopfile = CACHE / f"stop-{args.port}"
        if not args.managed:
            stopfile.unlink(missing_ok=True)

        if args.start:
            server.center.start(args.start)
        server.serve("AS2", managed=args.managed, stop_file=None if args.managed else stopfile)


if __name__ == "__main__":
    main()
