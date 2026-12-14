"""Optional long comparisons. Own only the subprocesses launched for this run."""

import argparse, json, socket, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "web"))
from runtime_config import SENSOR_CACHE as CACHE, SENSOR_PORT
from sensors.collector import BENCH_PROFILES
from sensors.transport import interface_for


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["wifi", "wired", "bridge"], required=True)
    p.add_argument("--ip", required=True)
    p.add_argument("--require-down")
    p.add_argument(
        "--profiles", nargs="+", choices=list(BENCH_PROFILES), default=["cloud", "imu", "pair", "motion", "high"]
    )
    p.add_argument("--seconds", type=int, default=310)
    p.add_argument("--smoke", action="store_true", help="Permit a short diagnostic, not an acceptance run")
    a = p.parse_args()
    if a.seconds <= 0:
        p.error("Duration must be positive")
    if a.seconds < 300 and not a.smoke:
        p.error("Use --smoke for shorter checks")
    interface_for(a.ip)
    with socket.socket() as sock:
        sock.settimeout(0.3)
        if sock.connect_ex(("127.0.0.1", SENSOR_PORT)) == 0:
            p.error("Stop the separate collector before the isolated suite")
    folder = CACHE / time.strftime("suite-%Y%m%dT%H%M%S")
    folder.mkdir(parents=True)
    print(folder, flush=True)
    for profile in a.profiles:
        out = folder / (profile + ".json")
        cmd = [
            sys.executable, "-X", "utf8", "-u", str(Path(__file__).with_name("bench-sensors.py")),
            "--source", a.source, "--ip", a.ip, "--seconds", str(a.seconds), "--profile", profile,
            "--report", str(out),
        ]
        if a.require_down:
            cmd.extend(["--require-down", a.require_down])
        with (folder / (profile + ".log")).open("ab") as log:
            subprocess.run(cmd, stdout=log, stderr=log, check=True, timeout=a.seconds + 60)
        data = json.loads(out.read_text(encoding="utf-8"))
        print(profile, data["duration_s"], {k: v["frames"] for k, v in data["metrics"].items()},
              "no samples:", sorted(set(data["requested"]) - data["metrics"].keys()), flush=True)


if __name__ == "__main__":
    main()
