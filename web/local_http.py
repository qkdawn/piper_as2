"""ASGI transport shared by the loopback tools and both isolated Python runtimes."""
import asyncio
from contextlib import ExitStack, suppress
from http.client import HTTPConnection, HTTPException
import json
import socket
import threading

from starlette.applications import Starlette
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware import Middleware
from starlette.requests import Request, ClientDisconnect
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
import uvicorn

from as2_page import WEB_DIR

CONNECTION_HEADERS = {"Cross-Origin-Resource-Policy": "same-origin", "Referrer-Policy": "no-referrer"}


def loopback(port, path, payload=None, timeout=2, *, content_type="application/json"):
    """Relay JSON or opaque control bytes to a fixed local service."""
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        body = payload if payload is None or isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        headers = {"Origin": f"http://127.0.0.1:{port}"}
        if content_type:
            headers["Content-Type"] = content_type
        conn.request("GET" if body is None else "POST", path, body, headers)
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    except HTTPException as exc:
        raise OSError("本机服务未响应") from exc
    finally:
        conn.close()


def result(pair):
    status, data = pair
    return JSONResponse(data, status)


def cloud(request, payload, topic, frame, sequence, tag):
    headers = {"X-Cloud-Topic": topic, "X-Cloud-Frame": frame, "X-Cloud-Sequence": str(sequence),
               "X-Cloud-State": "live", "ETag": tag}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(payload, media_type="application/octet-stream", headers=headers)


def json_body(request):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise ValueError("需要本机 JSON 请求")
    return json.loads(request.state.body)


def body_limit(path):
    if path == "/api/archive":
        return 8 * 1024**2
    if path in ("/resources", "/sensors/resources"):
        return 1024**2
    if path in ("/rtc", "/sensors/rtc"):
        return 524288
    if path == "/api/control" or path.startswith("/live/api/shortcut/"):
        return 2048
    if path.startswith("/sensors/") or path in ("/start", "/stop", "/select", "/record", "/finish", "/maps/action", "/slam"):
        return 1024
    return 512 if path in ("/check", "/status", "/disconnect", "/snapshot") else 256


async def read_body(request, limit):
    headers = request.headers
    if "transfer-encoding" in headers or len(headers.getlist("content-length")) > 1:
        raise ValueError("ambiguous body length")
    raw = headers.get("content-length", "0")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > len(str(limit)) or int(raw) > limit:
        raise ValueError("invalid body length")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > int(raw):
            raise ValueError("oversized request")
        data.extend(chunk)
    if len(data) != int(raw):
        raise ValueError("short request")
    return bytes(data)


class Loopback:
    def __init__(self, app, server, headers):
        self.app, self.server = app, server
        self.headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **headers}

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        async def respond(message):
            if message["type"] == "http.response.start":
                target = MutableHeaders(scope=message)
                for k, v in self.headers.items():
                    target.setdefault(k, v)
            await send(message)

        headers = Headers(scope=scope)
        host = headers.get("host", "")
        allowed = headers.getlist("host") == [host] and host in self.server.allowed_hosts
        origin = headers.getlist("origin") == ["http://" + host]
        if scope["type"] == "websocket":
            if not allowed or not origin or scope["query_string"]:
                return await send({"type": "websocket.close", "code": 1008})
        elif scope["method"] == "POST":
            if scope["path"] in ("/resources/upload", "/sensors/resources/upload"):
                length = headers.get("content-length", "")
                if not allowed or not origin:
                    return await JSONResponse({}, 403)(scope, receive, respond)
                if ("transfer-encoding" in headers or headers.getlist("content-length") != [length]
                        or not length.isdecimal() or len(length) > 13 or not int(length)):
                    return await JSONResponse({}, 400)(scope, receive, respond)
                return await self.app(scope, receive, respond)
            # Drain small requests before returning an error, including on Windows.
            request = Request(scope, receive)
            try:
                request.state.body = await asyncio.wait_for(read_body(request, body_limit(scope["path"])), 3)
            except (asyncio.TimeoutError, ClientDisconnect, ValueError):
                return await JSONResponse({"error": "无效请求"}, 400)(scope, receive, respond)
            allowed = allowed and origin
            if allowed and (scope["query_string"] or b"%" in scope.get("raw_path", b"")):
                return await JSONResponse({}, 404)(scope, receive, respond)
        if not allowed:
            return await JSONResponse({"error": "仅允许本机控制台操作"}, 403)(scope, receive, respond)
        await self.app(scope, receive, respond)


async def missing(request, exc):
    return JSONResponse({}, 404)


class LocalServer:
    """Bind before announcing readiness. Serve sync SDK calls on Starlette worker threads."""
    def __init__(self, port, routes, *, files=None, headers=None, **options):
        self.cleanup = ExitStack()
        self._stopped = threading.Event()
        self._stopped.set()
        with ExitStack() as startup:
            startup.callback(self.server_close)
            self.socket = socket.create_server(("127.0.0.1", port))
            self.cleanup.callback(self.socket.close)
            self.server_port = self.socket.getsockname()[1]
            self.allowed_hosts = {f"{host}:{self.server_port}" for host in ("127.0.0.1", "localhost")}
            self.configure(**options)

            def asset(request):
                file, mime = files[request.url.path]
                path = WEB_DIR / file
                if not path.is_file():
                    return JSONResponse({}, 404)
                return FileResponse(path, media_type=mime)

            static = [Route(path, asset) for path in files or ()]
            self.app = Starlette(routes=[*static, *routes], exception_handlers={404: missing, 405: missing},
                                 middleware=[Middleware(Loopback, server=self, headers=headers or {})])
            self.app.router.redirect_slashes = False
            self.app.state.server = self
            ws = "websockets-sansio" if any(isinstance(r, WebSocketRoute) for r in routes) else "none"
            config = uvicorn.Config(self.app, ws=ws, ws_max_size=1048576, ws_per_message_deflate=False,
                                    log_config=None, access_log=False, server_header=False, proxy_headers=False,
                                    lifespan="off", timeout_graceful_shutdown=5)
            self.runner = uvicorn.Server(config)
            startup.pop_all()

    def configure(self):
        pass

    def serve_forever(self):
        self._stopped.clear()
        try:
            self.runner.run(sockets=[self.socket])
        finally:
            self._stopped.set()

    def shutdown(self):
        self.runner.should_exit = True
        self._stopped.wait()

    def server_close(self):
        self.cleanup.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server_close()

    def serve(self, name, path="/", *, stop_file=None):
        if stop_file is not None:
            async def check_stop():
                if stop_file.exists():
                    self.runner.should_exit = True

            self.runner.config.callback_notify = check_stop
            self.runner.config.timeout_notify = 1
        print(f"{name} http://127.0.0.1:{self.server_port}{path}", flush=True)
        with suppress(KeyboardInterrupt):
            self.serve_forever()
