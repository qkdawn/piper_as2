"""Windows offline regression runner. Never takes control of a running dashboard."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))
from runtime_config import ROS_DISTRO


def run(*args):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def python(env, *args):
    run(ROOT/f".venv-{env}/Scripts/python.exe", "-B", "-X", "utf8", *args)


def browser_tests(run_navigation):
    from lab.mission import MISSION, MissionRunner
    from tests.as2_fixture import isolated_dashboard, running
    if run_navigation and not MissionRunner().replay_available:
        subprocess.run([*MISSION, "--demo", "--rebuild"], cwd=ROOT, stdout=subprocess.DEVNULL,
                       check=True, timeout=300)
    with running(isolated_dashboard()) as server:
        port = str(server.server_port)
        run("node", "tests/browser-drive.cjs", port)
        run("node", "tests/browser-live-navigation.cjs", port)
        run("node", "tests/browser-replay.cjs", port, "/sensors")
        run("node", "tests/browser-simulation.cjs", port, "--isolated-store")
        subprocess.run(["node", "tests/browser-navigation.cjs", *(["--run"] if run_navigation else [])],
                       cwd=ROOT, env=dict(os.environ, NAV_PORT=port, NAV_PATH="/lab"),
                       check=True, timeout=250)


def verify():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--browser", action="store_true", help="also test local Chrome and both sample bags")
    p.add_argument("--ros", action="store_true", help="rebuild WSL experiment and refresh derived ROS results")
    p.add_argument("--bags", nargs="*", default=[], help="optional ROS CDR recording folders")
    p.add_argument("--dashboard-child", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.dashboard_child:
        return browser_tests(args.ros)
    if args.browser:
        os.environ["AS2_TEST_BROWSER"] = "1"
    run("npm.cmd" if os.name == "nt" else "npm", "--prefix", "frontend", "run", "build")
    python("webrtc", "-m", "unittest", "discover", "-s", "tests")
    for suite in ("test_as2_sensors", "test_body_capture", "test_sensor_mapping", "test_resource_library", "test_capture_grid",
                  "test_walk", "test_walk_cold", "test_walk_extrinsics"):
        python("dds310", "-m", "unittest", "discover", "-s", "tests", "-p", suite + ".py")
    python("sim", "-m", "unittest", "discover", "-s", "tests/sim")
    node_tests = sorted((ROOT / "tests").glob("*.test.*js"))
    run("node", "--test", *node_tests)
    if args.ros:
        for mode in ("check", "build", "cdr"):
            run("wsl.exe", "-d", ROS_DISTRO, "--exec", "bash", "ros2_ws/run-offline.sh",
                mode, *(args.bags if mode == "cdr" else ()))
        run("wsl.exe", "-d", ROS_DISTRO, "--exec", "bash", "ros2_ws/run-offline.sh",
            "nav-bench", "T01")
    if args.browser:
        python("webrtc", "script/verify-offline.py", "--dashboard-child", *(["--ros"] if args.ros else []))
    print("Selected offline checks passed.", flush=True)


if __name__ == "__main__":
    try:
        import tempfile
        (ROOT / ".cache").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as home:
            os.environ.update(AS2_RESOURCE_HOME=home, TEMP=home, TMP=home)
            verify()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
