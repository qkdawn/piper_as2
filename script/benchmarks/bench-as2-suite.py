"""Optional long comparisons. Own only the subprocesses launched for this run."""

import argparse, json, socket, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "web"))
from sensors.collector import CLOUD, LASER_IMU, NORMAL, CACHE
from sensors.adapters import RTC
from sensors.transport import interface_for

GROUPS = {
    "cloud": {CLOUD},
    "imu": {LASER_IMU},
    "pair": {CLOUD, LASER_IMU},
    "motion": {CLOUD, LASER_IMU, "rt/lf/sportmodestate", "rt/lf/lowstate"},
    "high": NORMAL | {"rt/lowstate", "rt/sportmodestate"},
    "normal": NORMAL,
}


def stop(proc):
    if proc and proc.poll() is None:
        proc.stdin.close()
        try:
            proc.wait(timeout=9)
        except subprocess.TimeoutExpired:
            proc.terminate()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["wifi", "wired", "bridge", "rtc"], required=True)
    p.add_argument("--ip", required=True)
    p.add_argument("--robot", default="192.168.1.96")
    p.add_argument("--require-down")
    p.add_argument(
        "--profiles", nargs="+", choices=list(GROUPS), default=["cloud", "imu", "pair", "motion", "high"]
    )
    p.add_argument("--seconds", type=int, default=310)
    p.add_argument(
        "--restart-local-bridge", action="store_true", help="Interrupt only our own bridge once halfway"
    )
    p.add_argument("--smoke", action="store_true", help="Permit a short diagnostic, not an acceptance run")
    a = p.parse_args()
    if a.seconds < 300 and not a.smoke:
        p.error("Use --smoke for shorter checks")
    if a.restart_local_bridge and a.source != "bridge":
        p.error("Use --source bridge")
    interface_for(a.ip)
    for port in (7447, 8780):
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                p.error("Stop the separate collector or bridge before the isolated suite")
    folder = CACHE / time.strftime("suite-%Y%m%dT%H%M%S")
    folder.mkdir()
    print(folder, flush=True)
    for profile in a.profiles:
        if a.source == "rtc" and not GROUPS[profile].intersection(RTC):
            print("Not supplied via WebRTC:", profile)
            continue
        with (folder / (profile + ".log")).open("ab") as log:

            def relay():
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-u",
                        str(ROOT / "script/as2-relay.py"),
                        "--supervised",
                        "--ip",
                        a.ip,
                        "--topics",
                        *sorted(GROUPS[profile]),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=log,
                )
                time.sleep(4)
                if proc.poll() is not None:
                    raise RuntimeError("Bridge startup failed")
                return proc

            child = bench = None
            try:
                if a.source == "bridge":
                    child = relay()
                out = folder / (profile + ".json")
                cmd = [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-u",
                    str(ROOT / "script/benchmarks/bench-sensors.py"),
                    "--source",
                    a.source,
                    "--ip",
                    a.ip,
                    "--robot",
                    a.robot,
                    "--seconds",
                    str(a.seconds),
                    "--profile",
                    profile,
                    "--report",
                    str(out),
                ]
                if a.require_down:
                    cmd.extend(["--require-down", a.require_down])
                bench = subprocess.Popen(cmd, stdout=log, stderr=log)
                if a.restart_local_bridge:
                    try:
                        bench.wait(timeout=a.seconds / 2)
                    except subprocess.TimeoutExpired:
                        stop(child)
                        time.sleep(6)
                        child = relay()
                if bench.wait() != 0:
                    raise RuntimeError("Capture failed, see " + str(log.name))
                data = json.loads(out.read_text(encoding="utf-8"))
                print(
                    profile,
                    data["duration_s"],
                    {k: v["frames"] for k, v in data["metrics"].items()},
                    "no samples:",
                    sorted(set(data["requested"]) - data["metrics"].keys()),
                    flush=True,
                )
            finally:
                if bench and bench.poll() is None:
                    bench.terminate()
                stop(child)


if __name__ == "__main__":
    main()
