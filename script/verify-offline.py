"""Windows offline regression runner. Never takes control of a running dashboard."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def python(env, *args):
    run(ROOT/f".venv-{env}/Scripts/python.exe", "-B", "-X", "utf8", *args)


def replay():
    mod = runpy.run_path(str(ROOT / "script/as2-sensors.py"))
    with mod["make_server"](0, {}) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            python("webrtc", "script/verify-offline.py", "--data-port", str(server.server_port))
        finally:
            server.shutdown()


def browser_tests(run_navigation, data_port):
    sys.path.insert(0, str(ROOT/"web"))
    from dashboard import make_server
    demo = ROOT/".cache/ros-lab/runtime/arena/demo.json"
    if run_navigation and not demo.is_file():
        subprocess.run(["wsl.exe", "-d", "AS2-ROS2", "--exec", "bash", "ros2_ws/run-offline.sh",
                        "mission", "--demo", "--rebuild"], cwd=ROOT, stdout=subprocess.DEVNULL,
                       check=True, timeout=300)
    with make_server(0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            port = str(server.server_port)
            if data_port:
                server.sensor_port = data_port
                return run("node", "tests/browser-replay.cjs", port, "/sensors")
            run("node", "tests/browser-drive.cjs", port)
            run("node", "tests/browser-simulation.cjs", port)
            subprocess.run(["node", "tests/browser-navigation.cjs", *(["--run"] if run_navigation else [])],
                           cwd=ROOT, env=dict(os.environ, NAV_PORT=port, NAV_PATH="/lab"),
                           check=True, timeout=250)
        finally:
            server.shutdown()


def verify():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser", action="store_true", help="also test local Chrome and both sample bags")
    p.add_argument("--ros", action="store_true", help="rebuild WSL experiment and refresh derived ROS results")
    p.add_argument("--bags", nargs="*", default=[], help="optional ROS CDR recording folders")
    p.add_argument("--replay-child", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--dashboard-child", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--data-port", type=int, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.dashboard_child or args.data_port:
        return browser_tests(args.ros, args.data_port)
    if args.replay_child:
        return replay()
    run("npm.cmd" if os.name == "nt" else "npm", "--prefix", "frontend", "run", "build")
    python("webrtc", "-m", "unittest", "discover", "-s", "tests")
    for suite in ("test_as2_sensors", "test_body_capture", "test_sensor_mapping"):
        python("dds310", "-m", "unittest", "discover", "-s", "tests", "-p", suite + ".py")
    python("sim", "-m", "unittest", "discover", "-s", "tests/sim")
    node_tests = sorted((ROOT / "tests").glob("*.test.*js"))
    run("node", "--test", *node_tests)
    if args.ros:
        for mode in ("check", "build", "cdr", "mapping", "localization"):
            run("wsl.exe", "-d", "AS2-ROS2", "--exec", "bash", "ros2_ws/run-offline.sh",
                mode, *(args.bags if mode == "cdr" else ()))
    if args.browser:
        python("dds310", "script/verify-offline.py", "--replay-child")
        python("webrtc", "script/verify-offline.py", "--dashboard-child", *(["--ros"] if args.ros else []))
    print("Selected offline checks passed.", flush=True)


if __name__ == "__main__":
    try:
        verify()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
