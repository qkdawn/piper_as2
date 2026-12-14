"""Export or serve the real-map offline planner without initializing robot services."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
import walk


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in {f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")}:
            return self.send_error(403)
        status, mime, data = walk.asset(urlsplit(self.path).path)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'none'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path)
    parser.add_argument("--serve", type=int)
    args = parser.parse_args()
    if args.export:
        walk.export(args.export)
    if args.serve:
        ThreadingHTTPServer(("127.0.0.1", args.serve), Handler).serve_forever()
    elif not args.export:
        parser.error("specify --serve PORT or --export FILE")
