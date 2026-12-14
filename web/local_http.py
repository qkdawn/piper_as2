"""Shared HTTP transport for the local AS2 services. No device SDK dependencies."""
from contextlib import ExitStack, suppress
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import urlsplit

from as2_page import PAGE_HEADERS, WEB_DIR

CONNECTION_HEADERS = {"Cross-Origin-Resource-Policy": "same-origin", "Referrer-Policy": "no-referrer"}


def loopback(port, path, payload=None, timeout=2):
    """Exchange data only between the local dashboard and its isolated DDS worker."""
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        conn.request("GET" if body is None else "POST", path, body,
                     {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.headers, response.read()
    except HTTPException as exc:
        raise OSError("本机服务未响应") from exc
    finally:
        conn.close()


class LocalServer(ThreadingHTTPServer):
    """Own the resources of one service, including partial startup and repeated close."""
    allow_reuse_address = os.name != "nt"

    def __init__(self, port, handler, **options):
        self.cleanup = ExitStack()
        with ExitStack() as startup:
            super().__init__(("127.0.0.1", port), handler)
            startup.callback(self.server_close)
            self.configure(**options)
            startup.pop_all()

    def configure(self):
        pass

    def server_close(self):
        try:
            self.cleanup.close()
        finally:
            super().server_close()

    def serve(self, name, path="/"):
        print(f"{name} http://127.0.0.1:{self.server_port}{path}", flush=True)
        with suppress(KeyboardInterrupt):
            self.serve_forever()


class LoopbackHandler(BaseHTTPRequestHandler):
    page_headers = {}
    files = {}
    reads = {}
    parse_query = True
    forbidden = missing = None
    response_headers = {}

    def log_message(self, *args):
        pass

    def valid_host(self):
        allowed = getattr(self.server, "allowed_hosts", None)
        if allowed is None:
            port = self.server.server_port
            allowed = (f"127.0.0.1:{port}", f"localhost:{port}")
        return self.headers.get("Host") in allowed

    def control_body(self, limit=256):
        """Read a small control request once, including before an early error reply."""
        if not hasattr(self, "_control_body"):
            if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
                raise ValueError("ambiguous body length")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= limit:
                raise ValueError("size")
            self._control_body = self.rfile.read(size)
            if len(self._control_body) != size:
                raise ValueError("short request")
        return self._control_body

    def same_origin(self):
        valid = self.valid_host() and self.headers.get("Origin") == "http://" + self.headers["Host"]
        # On Windows, closing on an unread request can reset the connection before the 403.
        if not valid and self.command == "POST":
            self.connection.settimeout(2)
            with suppress(ValueError, TimeoutError):
                self.control_body(524288 if self.path in ("/sensors/rtc", "/rtc") else 2048)
        return valid

    def reply(self, status, body=b"", kind=None, headers=None, *, cache="no-store"):
        self.send_response(status)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if kind:
            self.send_header("Content-Type", kind)
        if self.protocol_version == "HTTP/1.1" and self.close_connection:
            self.send_header("Connection", "close")
        if self.protocol_version != "HTTP/1.1" or status not in (204, 304):
            self.send_header("Content-Length", str(len(body)))
        for name, value in (self.page_headers | (headers or {})).items():
            self.send_header(name, str(value))
        self.end_headers()
        try:
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json_body(self, limit):
        if (self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            raise ValueError("需要本机 JSON 请求")
        size = int(self.headers["Content-Length"])
        if not 0 < size <= limit:
            raise ValueError("需要本机 JSON 请求")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("short request")
        return json.loads(data)

    def json(self, status, result):
        self.reply(status, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def end_headers(self):
        for name, value in self.response_headers.items():
            self.send_header(name, value)
        super().end_headers()

    def redirect(self, target):
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403) if self.forbidden is None else self.json(403, self.forbidden)
        self.url = urlsplit(self.path)
        path = self.url.path if self.parse_query else self.path
        if path in self.reads:
            return self.json(*self.reads[path](self))
        if path in self.files:
            file, mime = self.files[path]
            file = WEB_DIR / file
            try:
                content = file.read_bytes()
            except OSError:
                return self.file_unavailable()
            return self.reply(200, content, mime)
        return self.get(path)

    def file_unavailable(self):
        return self.not_found()

    def not_found(self):
        return self.reply(404) if self.missing is None else self.json(404, self.missing)


class LocalHandler(LoopbackHandler):
    page_headers = PAGE_HEADERS
    parse_query = False
    forbidden = missing = {}
    timeout = 3

    def get(self, path):
        return self.not_found()

    def camera_frame(self, camera):
        from as2_camera import CameraUnavailable
        try:
            self.reply(200, camera.frame(), "image/jpeg")
        except CameraUnavailable as exc:
            self.json(503, {"error": str(exc)})
