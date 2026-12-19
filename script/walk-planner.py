"""Export or serve the real-map offline planner without initializing robot services."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from navigation import walk


def serve(port):
    from as2_page import PAGE_HEADERS
    from local_http import LocalServer

    with LocalServer(port, walk.routes(), assets=True, headers=PAGE_HEADERS) as server:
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
