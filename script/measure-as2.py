"""Reproducible, subscriber-only DDS capture report. Stores metadata and one compact sample per sensor."""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.collector import Capture, CLOUD, ROBOT, NORMAL, load_peers
from sensors.transport import interface_for


def iso():
    return datetime.now(timezone.utc).isoformat()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ip", required=True)
    p.add_argument("--domain", type=int, default=0)
    p.add_argument("--discovery", choices=("peer", "multicast", "both"), default="multicast")
    p.add_argument("--peer", action="append", default=[])
    p.add_argument("--from-trace", type=Path)
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--profile", choices=("all", "normal", "telemetry", "cloud"), default="normal")
    p.add_argument(
        "--continuous",
        action="store_true",
        help="Disable wireless preview pacing and use reliable readers where offered",
    )
    p.add_argument("--require-down", help="Reject entire run if this wired interface is ever up")
    p.add_argument("--require-interface")
    args = p.parse_args()
    nic = interface_for(args.ip)
    if args.require_interface and args.require_interface != nic:
        p.error("Interface mismatch")

    def check():
        stats = psutil.net_if_stats()
        if args.require_down and stats.get(args.require_down) and stats[args.require_down].isup:
            raise RuntimeError("Cable connected: " + args.require_down)
        if interface_for(args.ip) != nic:
            raise RuntimeError("Network changed")

    check()
    peers = load_peers(args.from_trace) + args.peer
    selected = {"normal": NORMAL, "all": set(ROBOT), "telemetry": set(ROBOT) - {CLOUD}, "cloud": {CLOUD}}[
        args.profile
    ]
    capture = Capture(args.ip, args.discovery, peers, selected, args.domain)
    if args.continuous:
        capture.paced = False
        capture.dds.prefer_reliable = True
    start = time.perf_counter()
    report = args.report
    report.parent.mkdir(parents=True, exist_ok=True)
    entry = dict(
        started=iso(),
        expected_seconds=args.seconds,
        require_down=args.require_down,
        peers=peers,
        profile=args.profile,
        windows=[],
        complete=False,
    )
    counters = psutil.net_io_counters(pernic=True)[nic]
    previous = 0

    def save():
        out = dict(entry, ended=iso(), **capture.report(full=True))
        tmp = report.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, default=str), encoding="utf8")
        os.replace(tmp, report)

    try:
        while True:
            capture.step()
            elapsed = time.perf_counter() - start
            if elapsed - previous >= 1 or elapsed >= args.seconds:
                check()
                previous = elapsed
                stats = psutil.net_if_stats()
                sample = dict(
                    elapsed=round(elapsed, 3),
                    nic_bytes=psutil.net_io_counters(pernic=True)[nic].bytes_recv - counters.bytes_recv,
                    wired_up=bool(
                        args.require_down and stats.get(args.require_down) and stats[args.require_down].isup
                    )
                    if args.require_down
                    else None,
                    cloud_pauses=capture.pauses,
                    stamps={t: m.stamp for t, m in capture.metrics.items() if m.stamp is not None},
                    frames={t: m.n for t, m in capture.metrics.items()},
                )
                entry["windows"].append(sample)
                if len(entry["windows"]) % 10 == 0 or len(entry["windows"]) == 1:
                    print(round(elapsed), nic, len(capture.observed), sample["frames"], flush=True)
                    save()
                if elapsed >= args.seconds:
                    entry["complete"] = True
                    break
    finally:
        save()
    print("Report", report)
    for t, m in capture.report(True)["metrics"].items():
        print(t, m["frames"], m["mean_hz"], m["mean_mbps"], m["max_gap_ms"], m["errors"], m["issues"])


if __name__ == "__main__":
    main()
