"""Loopback HTTP helpers shared by the standalone services and dashboard."""
import json
from http.server import BaseHTTPRequestHandler


class LocalHTTP(BaseHTTPRequestHandler):
    page_headers = {}
    request_timeout = 3

    def setup(self):
        self.request.settimeout(self.request_timeout)
        super().setup()

    def reply(self, status, content_type, content, headers=None, cache="no-store"):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if status != 204 and (status != 304 or content):
            self.send_header("Content-Length", str(len(content)))
        if self.close_connection and self.protocol_version == "HTTP/1.1":
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in {**self.page_headers, **(headers or {})}.items():
            self.send_header(name, str(value))
        try:
            self.end_headers()
            if status not in (204, 304):
                self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json(self, status, result):
        self.reply(status, "application/json; charset=utf-8", json.dumps(result, ensure_ascii=False).encode())

    def valid_host(self):
        allowed = getattr(self.server, "allowed_hosts", None)
        if allowed is None:
            port = self.server.server_port
            allowed = (f"127.0.0.1:{port}", f"localhost:{port}")
        return self.headers.get("Host") in allowed

    def valid_origin(self):
        return self.valid_host() and self.headers.get("Origin") == "http://" + self.headers["Host"]

    def redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def valid_framing(self):
        return not self.headers.get("Transfer-Encoding") and len(self.headers.get_all("Content-Length", [])) <= 1

    def content_length(self):
        if not self.valid_framing():
            raise ValueError("请求长度无效")
        return int(self.headers.get("Content-Length", "0"))

    def json_body(self, limit=256):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("expected JSON")
        return json.loads(self.control_body(limit))

    def control_body(self, limit=256):
        """Read a small control request once, including before an early error reply."""
        if not hasattr(self, "_control_body"):
            size = self.content_length()
            if not 0 <= size <= limit:
                raise ValueError("size")
            self._control_body = self.rfile.read(size)
            if len(self._control_body) != size:
                raise ValueError("short request")
        return self._control_body
