"""Export or serve the real-map offline planner without initializing robot services."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import walk
from local_http import LoopbackHandler, LocalServer


class Handler(LoopbackHandler):
    page_headers = {"Content-Security-Policy": "default-src 'self'; connect-src 'none'; frame-ancestors 'none'"}

    def get(self, path):
        status, mime, data = walk.asset(path)
        self.reply(status, data, mime)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path)
    parser.add_argument("--serve", type=int)
    args = parser.parse_args()
    if args.export:
        walk.export(args.export)
    if args.serve:
        with LocalServer(args.serve, Handler) as server:
            server.serve("AS2", "/walk/")
    elif not args.export:
        parser.error("specify --serve PORT or --export FILE")
