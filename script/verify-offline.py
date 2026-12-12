"""Windows offline regression runner. Never takes control of a running dashboard."""
import argparse
from pathlib import Path
import runpy
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
BAGS = ("sensor-recordings/as2-20261212T140115-180748Z", "sensor-recordings/as2-20261212T140421-856784Z")


def run(*args):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def python(env, *args):
    run(ROOT/f".venv-{env}/Scripts/python.exe", "-B", "-X", "utf8", *args)


def replay():
    mod = runpy.run_path(str(ROOT / "script/as2-sensors.py"))
    with mod["ThreadingHTTPServer"](("127.0.0.1", 0), mod["Handler"]) as server:
        server.center = mod["Center"]({})
        server.replay_only = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run("node", "tests/browser-replay.cjs", str(server.server_port))
        finally:
            server.shutdown()
            server.center.stop()


def verify():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser", action="store_true", help="also test local Chrome and both sample bags")
    p.add_argument("--ros", action="store_true", help="rebuild WSL experiment and refresh derived ROS results")
    p.add_argument("--replay-child", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.replay_child:
        return replay()
    for env, path, options in (("webrtc", "tests", ()),
                               ("dds310", "tests", ("-p", "test_as2_sensors.py")),
                               ("sim", "tests/sim", ())):
        python(env, "-m", "unittest", "discover", "-s", path, *options)
    run("node", "--test", "tests/dashboard.test.js", "tests/as2-twin.test.mjs")
    if args.ros:
        for mode in ("check", "build", "cdr", "mapping", "localization"):
            run("wsl.exe", "-d", "Ubuntu", "--exec", "bash", "ros2_ws/run-offline.sh",
                mode, *(BAGS if mode == "cdr" else ()))
    if args.browser:
        python("dds310", "script/verify-offline.py", "--replay-child")
        python("webrtc", "script/test-lab.py", "--simulation", *(["--nav2"] if args.ros else []))
    print("Selected offline checks passed.", flush=True)


if __name__ == "__main__":
    try:
        verify()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
