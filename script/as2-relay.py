"""Run AS2 acquisition and officially released Zenoh bridge in separate DDS domains."""

import argparse, json, os, subprocess, sys, time, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
from runtime_config import SENSOR_CACHE as CACHE
from sensors.collector import Capture, NORMAL, load_peers
from sensors.schema import root, ROBOT, CLOUD
from sensors.relay import LOCAL_XML, LOCAL_DOMAIN, Mirror, SENSORS


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kind", choices=["ros2dds", "dds"], default="dds")
    p.add_argument("--ip", required=True)
    p.add_argument("--wired", action="store_true")
    p.add_argument("--domain", type=int, default=0)
    p.add_argument("--trace", type=Path, default=CACHE / "jetson-current.txt")
    p.add_argument("--seconds", type=int, default=0)
    p.add_argument("--supervised", action="store_true", help="Exit when the parent closes stdin")
    p.add_argument("--topics", nargs="+", choices=sorted(SENSORS))
    p.add_argument("--report", type=Path, default=CACHE / "relay.json")
    args = p.parse_args()
    if args.domain == LOCAL_DOMAIN:
        p.error("The robot and loopback domain must differ")
    kind = args.kind
    exe = (
        root
        / f".cache/zenoh/{kind}-release"
        / ("zenoh-bridge-" + kind + (".exe" if os.name == "nt" else ""))
    )
    if not exe.exists():
        p.error("Install the pinned bridge with script/setup-zenoh.py")
    cfg = root / f"deploy/zenoh/{kind}.json5"
    env = dict(
        os.environ,
        CYCLONEDDS_URI=LOCAL_XML,
        ROS_DOMAIN_ID=str(LOCAL_DOMAIN),
        ROS_DISTRO="foxy",
        ROS_LOCALHOST_ONLY="0",
        RUST_LOG=os.environ.get("RUST_LOG", "info"),
    )
    peers = [] if args.wired else load_peers(args.trace)
    # A newer, confirmed robot locator can supplement the last full ROS trace.
    extra = CACHE / "body-peers.txt"
    if (not args.wired and args.trace == CACHE / "jetson-current.txt" and extra.exists()
            and extra.stat().st_mtime > args.trace.stat().st_mtime):
        peers = sorted(set(peers + load_peers(extra)))
    topics = set(args.topics or NORMAL)
    if not topics <= SENSORS.intersection(ROBOT):
        p.error("Unsupported sensor")
    mirror = Mirror()
    stop = threading.Event()
    pause_cloud = threading.Event()
    if args.supervised:

        def watch():
            # A supervised session may narrow its startup whitelist, never extend it.
            while True:
                flag = sys.stdin.buffer.read(1)
                if flag == b"0":
                    pause_cloud.set()
                elif flag == b"1":
                    pause_cloud.clear()
                else:
                    stop.set()
                    return

        threading.Thread(target=watch, daemon=True).start()
    with subprocess.Popen([str(exe), "-c", str(cfg)], env=env) as proc:
        try:
            time.sleep(1)
            if proc.poll() is not None:
                raise RuntimeError("Zenoh startup failed")
            capture = Capture(args.ip, "multicast" if args.wired else "peer", peers, topics, args.domain)
            capture.on_cdr = mirror.copy
            start = last = time.perf_counter()

            def save():
                r = capture.report()
                data = {
                    k: r[k] for k in ("interface", "ip", "domain", "duration_s", "cloud_pauses", "errors")
                }
                data.update(
                    kind=kind,
                    bridge_pid=proc.pid,
                    relay_pid=os.getpid(),
                    time=time.time(),
                    copies=mirror.count,
                    write_errors=mirror.errors,
                    publishers={t: v for t, v in r["observed"].items() if t in topics},
                    metrics={
                        k: {a: b for a, b in v.items() if a != "sample"} for k, v in r["metrics"].items()
                    },
                )
                tmp = args.report.with_suffix(".tmp")
                try:
                    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, args.report)
                except OSError as exc:
                    # A Windows reader may briefly lock the status file. Metadata
                    # is optional and is refreshed next second without pausing DDS.
                    print("Skipped relay status update:", type(exc).__name__, flush=True)

            while proc.poll() is None:
                if stop.is_set():
                    return
                if pause_cloud.is_set() == (CLOUD in capture.selected) and CLOUD in topics:
                    capture.selected = topics - {CLOUD} if pause_cloud.is_set() else topics.copy()
                    capture.last_poll = 0
                    capture.metrics.pop(CLOUD, None)
                    capture.clouds.pop(CLOUD, None)
                    capture.resume_at = 0
                capture.step()
                now = time.perf_counter()
                if now - last >= 1:
                    last = now
                    save()
                if args.seconds and now - start >= args.seconds:
                    save()
                    return
            raise RuntimeError("Official bridge exited")
        except KeyboardInterrupt:
            pass
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=6)


if __name__ == "__main__":
    run()
