"""Parameters and process supervision for isolated ROS integration tests."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import signal
import shutil
import subprocess
import tempfile
import time

from .lio_map import TAG, PCD
from .loopback import profiles

LYRICAL = os.getenv("ROS_DISTRO") == "lyrical"
# Native maps encode unknown cells as 205. Their occupancy of 50/255 must
# remain above Nav2's free threshold even when loading a historical map.
FREE_THRESHOLD = .196


def map_server_yaml(work):
    path = work / "room.yaml"
    if not (work/PCD).is_file() or not path.read_text(encoding="utf8").startswith(TAG):
        raise ValueError("A FAST-LIO2 cloud map is required")
    import yaml
    meta = yaml.safe_load(path.read_text(encoding="utf8"))
    if not isinstance(meta, dict):
        raise ValueError("invalid map metadata")
    if (meta.get("image") == "room.pgm" and meta.get("mode") == "trinary"
            and meta.get("negate") == 0 and meta.get("free_thresh") == .25):
        # Keep the original YAML, its fingerprint and map-bound tasks intact.
        path = work / "room-nav2.yaml"
        meta["free_thresh"] = FREE_THRESHOLD
        path.write_text(yaml.safe_dump(meta), encoding="utf8")
    return path


def settings(mode, work):
    if mode == "mapping":
        return [], {}
    if mode != "localization":
        raise ValueError("Unsupported navigation mode")
    common = dict(use_sim_time=True)
    configs = dict(
        map_server=dict(**common, yaml_filename=str(map_server_yaml(work)), frame_id="map"),
        planner_server=dict(**common, planner_plugins=["GridBased"]),
        lifecycle_manager=dict(**common, autostart=True, bond_timeout=0.,
                               node_names=["map_server", "planner_server"]))
    programs = [("nav2_map_server", "map_server"), ("nav2_planner", "planner_server"),
                ("nav2_lifecycle_manager", "lifecycle_manager")]
    params = {name: {"ros__parameters":value} for name, value in configs.items()}
    costmap = dict(**common, global_frame="map", robot_base_frame="base_footprint",
                   resolution=.05, track_unknown_space=True,
                   static_layer=dict(plugin="nav2_costmap_2d::StaticLayer",
                                     map_subscribe_transient_local=True))
    params["global_costmap"] = dict(global_costmap={"ros__parameters":costmap})
    return programs, params


def require_isolation():
    if (os.getenv("ROS_DOMAIN_ID") != ("76" if LYRICAL and os.getenv("AS2_NAV_BENCH") == "1" else "75")
            or (not LYRICAL and os.getenv("ROS_LOCALHOST_ONLY") != "1")
            or (LYRICAL and (os.getenv("ROS_AUTOMATIC_DISCOVERY_RANGE") != "SYSTEM_DEFAULT"
                             or os.getenv("ROS_STATIC_PEERS")))
            or os.getenv("RMW_IMPLEMENTATION") != "rmw_cyclonedds_cpp"
            or os.getenv("CYCLONEDDS_URI") not in profiles(LYRICAL)):
        raise RuntimeError("requires isolated loopback configuration")


@contextmanager
def isolated_ros():
    import rclpy
    require_isolation()
    rclpy.init()
    try:
        yield
    finally:
        rclpy.try_shutdown()


@contextmanager
def services(node, work, configure=None):
    """Keep ROS services inside the lifetime of their owning simulation node."""
    try:
        if node.mode == "unmapped":
            # Only the plant and measured sensors run until an explicit survey or map selection.
            yield ()
        else:
            with _processes(node, work, configure) as children:
                yield children
    finally:
        node.destroy_node()


def timing_environment(node, config):
    """Only the controller child sees the optional pluginlib overlay."""
    choice = os.getenv("AS2_MPPI_TIMING")
    required = choice == "1"
    if not LYRICAL or "controller_server" not in config:
        return None
    if not required and (choice is not None or os.getenv("AS2_NAV_BENCH") != "1"):
        return None
    source = Path(__file__).resolve().parents[3]
    lab = source.parent / ".cache/ros-lab/lyrical"
    if not required and not (lab/"timing-active").exists():
        return None
    name = (lab/"timing-active").read_text().strip()
    if not name.startswith("timing-") or Path(name).name != name:
        raise ValueError("Invalid timing overlay")
    overlay = lab/name
    prefix = Path(os.environ["CONDA_PREFIX"]).resolve()
    files = (source/"timed_mppi.cpp", source/"lyrical-linux-64.lock", overlay/"lib/libas2_timed_mppi.so")
    if ((overlay/"ros-prefix").read_text().strip() != str(prefix)
            or (overlay/"sha256").read_text().splitlines() !=
            [hashlib.sha256(file.read_bytes()).hexdigest() for file in files]):
        if not required:
            node.get_logger().warning("Ignoring stale timing overlay, rebuild with ros2_ws/build-timing.sh")
            return None
        raise RuntimeError("Rebuild the local Lyrical timing overlay")
    server = config["controller_server"]["ros__parameters"]
    if server["FollowPath"]["plugin"] != "nav2_mppi_controller::MPPIController":
        raise ValueError("Timing requires the official MPPI plugin")
    server["FollowPath"]["plugin"] = "as2_sim::TimedMPPI"
    node.timing_hz = server["controller_frequency"]
    return dict(os.environ, AMENT_PREFIX_PATH=str(overlay)+os.pathsep+str(prefix))


def free_heading_tree(work, network):
    return str(work / ("routing-free.xml" if network else "navigate-free.xml"))


def configure_navigation(config, work, network):
    """Use the installed Nav2 trees, with planner selection per user station."""
    import xml.etree.ElementTree as ET

    share = Path(os.environ["CONDA_PREFIX"]) / "share/nav2_bt_navigator/behavior_trees"
    source = share / ("navigate_w_routing_global_planning_and_control_w_recovery.xml"
                      if network else "navigate_to_pose_w_replanning_and_recovery.xml")
    tree = ET.parse(source)
    if network:
        config["route_server"]["ros__parameters"]["graph_filepath"] = str(network)
        # The large-site example overrides the RemovePassedGoals plugin default.
        # Use the installed plugin's own radius for indoor route nodes.
        tree.find(".//RemovePassedGoals").attrib.pop("radius", None)
        source = work / "routing.xml"
        tree.write(source, encoding="utf-8")
    config["bt_navigator"]["ros__parameters"]["default_nav_to_pose_bt_xml"] = str(source)
    tree.find(".//PlannerSelector").set("default_planner", "FreeHeading")
    tree.write(free_heading_tree(work, network), encoding="utf-8")


@contextmanager
def _processes(node, work, configure):
    import yaml

    mode = node.mode

    programs, config = settings(mode, work)
    if configure:
        configure(programs, config)
    from .lio_bridge import configure_lio
    configure_lio(programs, config)
    if mode == "localization":
        network = getattr(getattr(node, "navigator", None), "network", None)
        configure_navigation(config, work, network)
        from .tracking import parameter_summary
        node.nav_params.update(parameter_summary(config))
    controller_env = timing_environment(node, config)
    # A synchronous write to a host-mounted log can stall a waypoint
    # transition as well as MPPI. Keep both log streams off disk until exit.
    spool = tempfile.TemporaryDirectory(dir="/dev/shm") if mode == "localization" else None
    logs = Path(spool.name) if spool else work
    node.controller_log = logs/"controller_server.log"
    params = work / (mode+".yaml")
    params.write_text(yaml.safe_dump(config), encoding="utf8")
    children = []
    try:
        for package, exe, *args in programs:
            binary = Path(os.environ["CONDA_PREFIX"]) / "lib" / package / exe
            target = logs/(exe+".log")
            with target.open("w") as log:
                env = controller_env if exe == "controller_server" else None
                if exe == "fastlio_mapping":
                    env = dict(os.environ, AS2_REPLAY_ONLY="1")
                if spool:
                    env = dict(env or os.environ, ROS_LOG_DIR=str(logs/"ros"))
                child = subprocess.Popen([str(binary), "--ros-args", "--params-file", str(params), *args],
                                         stdout=log, stderr=subprocess.STDOUT,
                                         env=env)
                children.append(child)
                if exe == "fastlio_mapping" and node.mode == "localization":
                    node.lio.initialize(child)
                if (mode == "localization"
                        and exe in config["lifecycle_manager"]["ros__parameters"]["node_names"]):
                    wait_for_lifecycle(node, child, exe)
        yield children
    finally:
        # Stop publishing before the monitor destroys its lifecycle publishers.
        # Lyrical can otherwise dispatch a queued Twist during on_cleanup().
        for child, program in zip(children, programs):
            exe = program[1]
            if exe == "velocity_smoother" and child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=1.)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                try:
                    drain_monitor(node)
                except Exception as error:
                    node.get_logger().warning(f"Monitor shutdown interrupted: {error}")
        for child in children:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
        deadline = time.monotonic()+4
        for child in children:
            try:
                child.wait(timeout=max(.05, deadline-time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if spool:
            for log in logs.glob("*.log"):
                shutil.copyfile(log, work/log.name)
            if (logs/"ros").exists():
                shutil.copytree(logs/"ros", work/"controller-ros", dirs_exist_ok=True)
            spool.cleanup()


def wait_for_lifecycle(node, child, exe):
    """Stagger local DDS discovery without advancing the plant or /clock."""
    from lifecycle_msgs.srv import GetState
    client = node.create_client(GetState, f"/{exe}/get_state")
    try:
        deadline = time.monotonic()+5.
        while child.poll() is None and time.monotonic() < deadline:
            if client.wait_for_service(timeout_sec=.05):
                if child.poll() is None:
                    return
                break
        raise RuntimeError(f"{exe} unavailable during DDS startup")
    finally:
        node.destroy_client(client)


def drain_monitor(node):
    """Finish pending simulated-time TF lookups before the monitor's SIGINT cleanup."""
    import rclpy
    from lifecycle_msgs.msg import Transition
    from lifecycle_msgs.srv import ChangeState
    from rclpy.time import Time
    from rosgraph_msgs.msg import Clock

    if not rclpy.ok() or not hasattr(node, "stamp"):
        return
    client = node.create_client(ChangeState, "/collision_monitor/change_state")
    try:
        if not client.wait_for_service(timeout_sec=.3):
            return
        request = ChangeState.Request()
        request.transition.id = Transition.TRANSITION_DEACTIVATE
        future = client.call_async(request)
        # The plant loop and velocity source have stopped. Only move the ROS
        # clock forward until the single-threaded monitor processes the request.
        now = Time.from_msg(node.stamp).nanoseconds
        for i in range(1, 21):
            node.clock_pub.publish(Clock(clock=Time(nanoseconds=now+i*100_000_000).to_msg()))
            rclpy.spin_until_future_complete(node, future, timeout_sec=.05)
            if future.done():
                return
    finally:
        node.destroy_client(client)
