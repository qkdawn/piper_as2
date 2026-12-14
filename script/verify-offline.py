"""Windows offline regression runner. Never takes control of a running dashboard."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
import threading
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BAGS = ("sensor-recordings/as2-20261212T140115-180748Z", "sensor-recordings/as2-20261212T140421-856784Z")


def run(*args):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def python(env, *args):
    run(ROOT/f".venv-{env}/Scripts/python.exe", "-B", "-X", "utf8", *args)


def replay():
    mod = runpy.run_path(str(ROOT / "script/as2-sensors.py"))
    import resource_store

    # Never open the user's catalog: constructing Library can update incomplete jobs.
    with TemporaryDirectory() as tmp, mod["ThreadingHTTPServer"](("127.0.0.1", 0), mod["Handler"]) as server:
        resource_store.HOME = Path(tmp)
        server.center = mod["Center"]({})
        server.maps = mod["Maps"](server.center)
        server.library = mod["Library"](server.maps)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for name in ("tasks", "replay"):
                run("node", f"tests/browser/{name}.cjs", str(server.server_port))
        finally:
            server.shutdown()
            server.library.pool.shutdown()
            server.maps.close()
            server.center.stop()


def browser_tests(run_navigation):
    sys.path.insert(0, str(ROOT/"web"))
    from dashboard import make_server
    demo = ROOT/".cache/ros-lab/runtime/arena/demo.json"
    if run_navigation and not demo.is_file():
        subprocess.run(["wsl.exe", "-d", "AS2-ROS2", "--exec", "bash", "ros2_ws/run-offline.sh",
                        "mission", "--demo", "--rebuild"], cwd=ROOT, stdout=subprocess.DEVNULL,
                       check=True, timeout=300)
    from lab.mission import MissionRunner
    mission = MissionRunner(demo.parent)
    for name in ("seed.json", "demo.json"):
        try:
            mission.artifact(name)
        except (OSError, ValueError, KeyError) as error:
            raise SystemExit(f"Navigation replay requires matching {name}, room.yaml and room.pgm "
                             f"in {demo.parent}: {error}") from error
    with make_server(0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            port = str(server.server_port)
            run("node", "tests/browser/simulation.cjs", port)
            subprocess.run(["node", "tests/browser/navigation.cjs", *(["--run"] if run_navigation else [])],
                           cwd=ROOT, env=dict(os.environ, NAV_PORT=port, NAV_PATH="/lab"),
                           check=True, timeout=250)
        finally:
            server.shutdown()
            server.control.close()
            server.session.close()


def verify():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser", action="store_true", help="also test local Chrome and both sample bags")
    p.add_argument("--ros", action="store_true", help="rebuild WSL experiment and refresh derived ROS results")
    p.add_argument("--replay-child", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--dashboard-child", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.replay_child:
        return replay()
    if args.dashboard_child:
        return browser_tests(args.ros)
    python("webrtc", "-m", "unittest", "discover", "-s", "tests")
    python("sim", "-m", "unittest", "discover", "-s", "tests/sim")
    # Modules skipped in the WebRTC environment need the complete DDS stack.
    python("dds310", "-m", "unittest", "tests.test_as2_sensors", "tests.test_resource_library",
           "tests.test_sensor_mapping", "tests.test_walk", "tests.test_walk_cold", "tests.test_body_capture")
    node_tests = sorted((ROOT / "tests").glob("*.test.*js"))
    run("node", "--test", *node_tests)
    if args.ros:
        for mode in ("check", "build", "cdr", "mapping", "localization"):
            run("wsl.exe", "-d", "AS2-ROS2", "--exec", "bash", "ros2_ws/run-offline.sh",
                mode, *(BAGS if mode == "cdr" else ()))
    if args.browser:
        python("dds310", "script/verify-offline.py", "--replay-child")
        python("webrtc", "script/verify-offline.py", "--dashboard-child", *(["--ros"] if args.ros else []))
    print("Selected offline checks passed.", flush=True)


if __name__ == "__main__":
    try:
        verify()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
