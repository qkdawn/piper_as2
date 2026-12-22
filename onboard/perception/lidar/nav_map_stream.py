"""Foxy read-only maps and optional three-way verification. Keep the wire format independent of ROS ABI."""
from collections import deque
import os
from pathlib import Path
import struct
import subprocess
from threading import Thread
from types import SimpleNamespace
import sys

import numpy as np

HEADER = struct.Struct('<Qd')
VERIFY_HEADER = struct.Struct('<Q4d')
VOXEL = struct.Struct('<4dI')
# Float seconds and ROS integer stamps differ by sub-microsecond rounding.
ROUNDING_NS = 1000


def join(heights, grids, *extra):
    queues = (heights, grids, *extra)
    while all(queues):
        stamps = [q[0][0] for q in queues]
        if max(stamps) - min(stamps) <= ROUNDING_NS:
            yield tuple(q.popleft() for q in queues)
        else:
            queues[stamps.index(min(stamps))].popleft()


def voxels(stream, queue):
    from nav_vendor_maps import voxel_layers
    while True:
        packet = stream.read(VOXEL.size)
        if not packet:
            return
        stamp, x, y, z, size = VOXEL.unpack(packet)
        if not 0 < size <= 77824 + 77824//255 + 16:
            raise ValueError('Invalid voxel reader length')
        origin = (x, y, z)
        bits = voxel_layers(SimpleNamespace(frame_id='odom', width=(128, 128, 38),
                            resolution=.05, origin=origin, src_size=77824, data=stream.read(size)))
        queue.append((round(stamp*1e9), origin, bits))


def serve(verify_volume=False):
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from unitree_go.msg import HeightMap
    from nav_msgs.msg import OccupancyGrid
    from nav_vendor_maps import height_surface, collision_layers

    rclpy.init()
    node = rclpy.create_node('as2_map_reader', enable_rosout=False, start_parameter_services=False)
    heights, grids = deque(maxlen=5), deque(maxlen=5)

    def grid(msg):
        t = msg.header.stamp
        grids.append((t.sec*10**9 + t.nanosec, collision_layers(msg), msg.info.resolution))

    node.create_subscription(HeightMap, '/utlidar/height_map_array',
                             lambda m: heights.append((round(m.stamp*1e9), height_surface(m))),
                             qos_profile_sensor_data)
    node.create_subscription(OccupancyGrid, '/utlidar/collision_grid', grid, qos_profile_sensor_data)
    out = sys.stdout.buffer
    if not verify_volume:
        while rclpy.ok():
            rclpy.spin_once(node)
            for (_, surface), (ns, layers, resolution) in join(heights, grids):
                out.write(HEADER.pack(ns, resolution))
                out.write(surface.astype('<f4', copy=False))
                out.write(np.packbits(layers))
                out.flush()
        return

    volume = deque(maxlen=5)
    child = subprocess.Popen([str(Path(__file__).with_name('voxel_reader'))], stdout=subprocess.PIPE,
                             env=dict(os.environ, LD_LIBRARY_PATH='/usr/local/lib'))
    reader = Thread(target=voxels, args=(child.stdout, volume), daemon=True)
    reader.start()
    try:
        while reader.is_alive():
            rclpy.spin_once(node, timeout_sec=.005)
            for (_, surface), (ns, layers, resolution), (_, origin, bits) in join(heights, grids, volume):
                out.write(VERIFY_HEADER.pack(ns, resolution, *origin))
                out.write(surface.astype('<f4', copy=False))
                out.write(np.packbits(layers))
                out.write(np.packbits(bits))
                out.flush()
        raise RuntimeError('AS2 voxel reader exited')
    finally:
        child.terminate()
        child.wait()


if __name__ == '__main__':
    serve(sys.argv[1:] == ['--verify-volume'])
