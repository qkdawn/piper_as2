"""Read-only LIO input diagnostics, optional local CDR export. No ROS graph."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.lio import prepare

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--trim-edges", action="store_true",
                        help="allow only boundary scans without full IMU coverage to be removed")
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.folder, args.output, trim_edges=args.trim_edges)))
    except ValueError as exc:
        parser.error(str(exc))
