"""Time-bounded read-only transport bench. No writes to the robot or control topics."""

import argparse, json, time, sys, statistics, os
from pathlib import Path
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from sensors.adapters import RTC, BridgeSource, RTCSource
from sensors.collector import CACHE, CLOUD, LASER_IMU, Capture, load_peers, NORMAL
from sensors.transport import interface_for

PROFILES = {
    "cloud": {CLOUD},
    "imu": {LASER_IMU},
    "pair": {LASER_IMU, CLOUD},
    "motion": {LASER_IMU, CLOUD, "rt/lf/sportmodestate", "rt/lf/lowstate"},
    "normal": NORMAL,
    "high": NORMAL | {"rt/lowstate", "rt/sportmodestate"},
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["wifi", "wired", "bridge", "rtc"], required=True)
    p.add_argument("--ip", required=True)
    p.add_argument("--require-down")
    p.add_argument("--robot", default="192.168.1.96")
    p.add_argument("--endpoint", default="tcp/127.0.0.1:7447")
    p.add_argument("--namespace", default="as2")
    p.add_argument("--profile", choices=PROFILES, default="normal")
    p.add_argument("--trace", type=Path, default=CACHE / "jetson-current.txt")
    p.add_argument("--seconds", type=int, default=310)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--domain", type=int, default=0)
    args = p.parse_args()
    wanted = PROFILES[args.profile]
    nic = interface_for(args.ip)
    dds = args.source in ("wired", "wifi")
    if dds:
        wifi = args.source == "wifi"
        adapter = Capture(
            args.ip,
            "peer" if wifi else "multicast",
            load_peers(args.trace) if wifi else [],
            wanted,
            args.domain,
        )
    elif args.source == "bridge":
        adapter = BridgeSource(args.endpoint, args.namespace)
    else:
        wanted = wanted.intersection(RTC)
        if not wanted:
            p.error("No WebRTC equivalent for this profile")
        adapter = RTCSource(args.robot)
    monitor = {"client": psutil.Process()}
    if args.source == "bridge" and (CACHE / "relay.json").exists():
        relay = json.loads((CACHE / "relay.json").read_text(encoding="utf8"))
        if time.time() - relay["time"] < 4 and args.endpoint == "tcp/127.0.0.1:7447":
            monitor.update({k: psutil.Process(relay[k + "_pid"]) for k in ("relay", "bridge")})
    if args.source == "rtc":
        monitor["webrtc"] = psutil.Process(adapter.child.pid)
    for proc in monitor.values():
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
        tmp = args.report.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        for i in range(6):
            try:
                os.replace(tmp, args.report)
                break
            except PermissionError:
                if i == 5:
                    raise
                time.sleep(0.01)

    prev = initial
    try:
        while True:
            if dds:
                adapter.step()
            else:
                adapter.update(wanted)
            now = time.perf_counter()
            if now - last < 1:
                continue
            link = psutil.net_if_stats().get(args.require_down)
            if (link and link.isup) or interface_for(args.ip) != nic:
                raise RuntimeError("Physical network changed")
            processes = {}
            for key, proc in monitor.items():
                try:
                    processes[key] = [proc.cpu_percent(), round(proc.memory_info().rss / 2**20, 2)]
                except psutil.NoSuchProcess:
                    pass
            rx = counter()
            w = dict(
                elapsed=round(now - start, 3),
                nic_rx_mbps=round((rx - prev) * 8e-6 / (now - last), 3),
                cpu_core_pct=round(sum(a for a, b in processes.values()), 2),
                rss_mib=round(sum(b for a, b in processes.values()), 2),
                processes=processes,
                frames={k: m.n for k, m in adapter.metrics.items()},
                stamps={k: m.stamp for k, m in adapter.metrics.items() if m.stamp},
                excluded_up=bool(link and link.isup) if args.require_down else None,
            )
            if args.source == "bridge" and "relay" in monitor:
                try:
                    relay = json.loads((CACHE / "relay.json").read_text(encoding="utf8"))
                    w.update(source_copies=relay["copies"], pauses=relay["cloud_pauses"])
                except OSError:
                    pass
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
        if hasattr(adapter, "close"):
            adapter.close()
    print("Saved", args.report)


if __name__ == "__main__":
    main()
