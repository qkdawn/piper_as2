"""Export or serve the real-map offline planner without initializing robot services."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import walk


def serve(port):
    from starlette.responses import Response
    from starlette.routing import Route
    from as2_page import ASSETS
    from local_http import LocalServer

    def asset(request):
        status, mime, data = walk.asset(request.url.path)
        return Response(data, status, media_type=mime)

    headers = {"Content-Security-Policy": "default-src 'self'; connect-src 'self'; frame-ancestors 'none'"}
    with LocalServer(port, [Route("/{path:path}", asset)], files=ASSETS, headers=headers) as server:
        server.serve("AS2", "/walk/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--serve", type=int)
    args = parser.parse_args()
    if args.export:
        walk.export(args.export)
    if args.serve:
        serve(args.serve)
    elif not args.export:
        parser.error("specify --serve PORT or --export FILE")
