"""Time-bounded read-only transport bench. No writes to the robot or control topics."""

import argparse, time, sys, statistics
from pathlib import Path
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))
from runtime_config import SENSOR_CACHE as CACHE
from sensors.collector import BENCH_PROFILES, Capture, bridge_peers, load_peers
from capture_report import BenchmarkLink, save_report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["wifi", "wired", "bridge"], required=True)
    p.add_argument("--ip", required=True)
    p.add_argument("--require-down")
    p.add_argument("--profile", choices=BENCH_PROFILES, default="normal")
    p.add_argument("--trace", type=Path, default=CACHE / "jetson-current.txt")
    p.add_argument("--seconds", type=int, default=310)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--domain", type=int, default=0)
    args = p.parse_args()
    wanted = BENCH_PROFILES[args.profile]
    link = BenchmarkLink(args.ip, args.require_down)
    nic = link.nic
    peers = []
    if args.source == "bridge":
        peers = bridge_peers(args.trace)
    elif args.source == "wifi":
        peers = load_peers(args.trace)
    mode = "multicast" if args.source == "wired" else "peer"
    adapter = Capture(args.ip, mode, peers, wanted, args.domain)
    proc = psutil.Process()
    proc.cpu_percent()

    def counter():
        return psutil.net_io_counters(pernic=True)[nic].bytes_recv

    start = last = time.perf_counter()
    initial = counter()
    windows = []
    out = dict(
        source=args.source,
        profile=args.profile,
        requested=sorted(wanted),
        ip=args.ip,
        nic=nic,
        start=time.time(),
        windows=windows,
        seconds=args.seconds,
        complete=False,
    )
    args.report.parent.mkdir(exist_ok=True, parents=True)

    def save():
        out.update(
            duration_s=round(time.perf_counter() - start, 3),
            overflow=getattr(adapter, "overflow", 0),
            reconnects=getattr(adapter, "reconnects", None),
            metrics={},
        )
        for k, m in adapter.metrics.items():
            r = m.report(time.perf_counter())
            r.pop("sample", None)
            out["metrics"][k] = r
        if windows:
            for key in ("cpu_core_pct", "rss_mib", "nic_rx_mbps"):
                out["mean_" + key] = round(statistics.mean(w[key] for w in windows), 3)
        save_report(args.report, out)

    prev = initial
    try:
        while True:
            adapter.step()
            now = time.perf_counter()
            if now - last < 1:
                continue
            excluded_up = link.check()
            cpu = proc.cpu_percent()
            memory = round(proc.memory_info().rss / 2**20, 2)
            rx = counter()
            w = dict(
                elapsed=round(now - start, 3),
                nic_rx_mbps=round((rx - prev) * 8e-6 / (now - last), 3),
                cpu_core_pct=cpu,
                rss_mib=memory,
                processes={"client": [cpu, memory]},
                pauses=adapter.pauses,
                frames={k: m.n for k, m in adapter.metrics.items()},
                stamps={k: m.stamp for k, m in adapter.metrics.items() if m.stamp},
                excluded_up=excluded_up,
            )
            windows.append(w)
            prev = rx
            last = now
            if len(windows) % 10 == 1:
                save()
                print(int(now - start), w["frames"], flush=True)
            if now - start >= args.seconds:
                out["complete"] = True
                break
    finally:
        save()
    print("Saved", args.report)


if __name__ == "__main__":
    main()
