"""Check a walk grid using a namespaced Nav2 map_server on loopback only."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import json


import rclpy
from lifecycle_msgs.srv import ChangeState
from nav_msgs.srv import GetMap


def call(node, service, name, request):
    client = node.create_client(service, "/walk_map_check/" + name)
    if not client.wait_for_service(timeout_sec=7):
        raise RuntimeError(name)
    future = client.call_async(request)
    rclpy.spin_until_future_complete(node, future, timeout_sec=7)
    if not future.done():
        raise RuntimeError("timeout " + name)
    return future.result()


def main(folder):
    if os.environ.get("ROS_LOCALHOST_ONLY") != "1" or os.environ.get("ROS_DOMAIN_ID") != "74":
        raise RuntimeError("requires isolated loopback domain 74")
    rclpy.init()
    node = rclpy.create_node("as2_grid_check")
    binary = Path(os.environ["CONDA_PREFIX"]) / "lib/nav2_map_server/map_server"
    child = subprocess.Popen(
        [
            str(binary),
            "--ros-args",
            "-r",
            "__ns:=/walk_map_check",
            "-p",
            "yaml_filename:=" + str(folder / "map.yaml"),
        ]
    )
    try:
        for state in [1, 3]:
            request = ChangeState.Request()
            request.transition.id = state
            if not call(node, ChangeState, "map_server/change_state", request).success:
                raise ValueError("Nav2 failed to configure or activate")
        msg = call(node, GetMap, "map_server/map", GetMap.Request()).map
        info = msg.info
        expected = json.loads((folder / "grid.json").read_text())
        w, h = expected["width"], expected["height"]
        origin = info.origin.position
        if (
            (info.width, info.height) != (w, h)
            or abs(info.resolution - expected["resolution"]) > 1e-6
            or max(abs(a - b) for a, b in zip([origin.x, origin.y], expected["origin"])) > 1e-6
        ):
            raise ValueError("geometry mismatch")
        pixels = (folder / "map.pgm").read_bytes().split(b"\n", 3)[3]
        codes = {0: 100, 127: -1, 254: 0}
        if list(msg.data) != [
            codes[pixels[(h - y - 1) * w + x]] for y in range(h) for x in range(w)
        ]:
            raise ValueError("grid mismatch")
        print("Nav2 map_server verified", w * h, "cells")
    finally:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
