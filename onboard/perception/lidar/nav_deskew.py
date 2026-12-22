"""Foxy domain 0, read-only. Send leveled scans over a private pipe to Lyrical."""
from collections import deque
import math
import os
import struct
import sys
import time
from typing import NamedTuple, Optional

import numpy as np


HEADER = struct.Struct('<QQI')
POSE = struct.Struct('<8d')  # raw xyz, xyzw and simultaneous factory body height


def factory_mode():
    source = os.getenv('AS2_NAV_ODOMETRY', 'fastlio')
    if source not in ('fastlio', 'robot_pose'):
        raise ValueError('Unknown AS2_NAV_ODOMETRY')
    if source == 'robot_pose' and os.getenv('AS2_OBSTACLE_SOURCE', 'utlidar') != 'utlidar':
        raise ValueError('robot_pose requires utlidar obstacle input')
    return source == 'robot_pose'


class PoseSample(NamedTuple):
    source_ns: int
    position: np.ndarray
    yaw: float
    orientation: np.ndarray
    height: Optional[float]
    local_ns: Optional[int]


def pose_time(poses, source, received):
    """Keep factory intervals unless they would put a pose after its own receipt."""
    if not poses:
        return received
    previous = poses[-1]
    return min(received, previous.local_ns + (source - previous.source_ns))


def scan_time(left, right, ns):
    """Map a delayed scan between the very same poses used for deskew."""
    elapsed = ns - left.source_ns
    return left.local_ns + elapsed * (right.local_ns - left.local_ns) // (right.source_ns - left.source_ns)


def interpolate(left, right, ns):
    t0, p0, a0 = left
    t1, p1, a1 = right
    if not t0 <= ns <= t1 or t0 == t1:
        raise ValueError('Pose timestamps do not bracket cloud')
    fraction = (ns-t0)/(t1-t0)
    return p0 + (p1-p0)*fraction, a0 + math.remainder(a1-a0, 2*math.pi)*fraction


def leveled(world, position, yaw):
    # robot_pose supplies the horizontal body origin and the vertical lidar
    # datum on this AS2. The vendor cloud is already gravity-aligned in odom.
    c, s = math.cos(yaw), math.sin(yaw)
    return (world-position) @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float32)


def body_points(level, footprint_from_body, mount):
    # Undo the footprint TF once for the existing body-space filters and CMU.
    footprint = level.copy()
    footprint[:, 2] += mount[2, 3]
    return (footprint-footprint_from_body[:3, 3]) @ footprint_from_body[:3, :3]


def timestamp(msg):
    if msg.header.frame_id.lstrip('/') != 'odom':
        raise ValueError('Expected factory odom frame')
    t = msg.header.stamp
    return t.sec*10**9 + t.nanosec


class HeightPairs:
    """Join the two Foxy topics by source time, regardless of callback order."""
    def __init__(self, emit):
        self.emit = emit
        self.pending = ({}, {})

    def add(self, side, ns, value):
        own, other = self.pending[side], self.pending[1-side]
        if ns in other:
            pair = (value, other.pop(ns))
            pose, height = pair if side == 0 else pair[::-1]
            if math.isfinite(height) and height > 0:
                self.emit(pose, height)
        else:
            own[ns] = value
            if len(own) > 128:
                del own[next(iter(own))]


def serve():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from geometry_msgs.msg import PoseStamped
    from sensor_msgs.msg import PointCloud2

    rclpy.init()
    node = rclpy.create_node('as2_deskew_reader', enable_rosout=False, start_parameter_services=False)
    poses = deque(maxlen=128)
    scans = deque(maxlen=5)
    output = sys.stdout.buffer
    factory = factory_mode()

    def pair():
        while scans and len(poses) >= 2:
            ns, received, msg = scans[0]
            if ns < poses[0][0]:
                scans.popleft()
                continue
            if ns > poses[-1][0]:
                return
            while poses[1][0] < ns:
                poses.popleft()
            p, yaw = interpolate(poses[0][:3], poses[1][:3], ns)
            scans.popleft()
            if msg.is_bigendian or [(f.name, f.offset, f.datatype) for f in msg.fields[:3]] != [
                    ('x', 0, 7), ('y', 4, 7), ('z', 8, 7)]:
                raise ValueError('Unexpected factory point layout')
            xyz = np.ndarray((msg.height, msg.width, 3), '<f4', buffer=msg.data,
                             strides=(msg.row_step, msg.point_step, 4)).reshape(-1, 3)
            points = leveled(xyz, p, yaw).astype('<f4', order='C', copy=False)
            if not len(points):
                continue
            local_ns = scan_time(poses[0], poses[1], ns) if factory else received
            output.write(HEADER.pack(local_ns, ns, len(points)))
            if factory:
                left, right = poses[0], poses[1]
                u = (ns-left[0])/(right[0]-left[0])
                q0, q1 = left.orientation, right.orientation
                if q0 @ q1 < 0:
                    q1 = -q1
                q = (1-u)*q0 + u*q1
                height = left.height + u*(right.height-left.height)
                output.write(POSE.pack(*p, *(q / np.linalg.norm(q)), height))
            output.write(points)
            output.flush()

    def pose(msg, height=None):
        ns = timestamp(msg)
        if poses and ns <= poses[-1][0]:
            poses.clear()
            scans.clear()
        p, q = msg.pose.position, msg.pose.orientation
        yaw = math.atan2(2*(q.w*q.z + q.x*q.y), 1-2*(q.y*q.y + q.z*q.z))
        orientation = np.array([q.x, q.y, q.z, q.w])
        local_ns = pose_time(poses, ns, time.time_ns()) if factory else None
        if factory:
            output.write(HEADER.pack(local_ns, ns, 0))
            output.write(POSE.pack(p.x, p.y, p.z, *orientation, height))
            output.flush()
        poses.append(PoseSample(ns, np.array([p.x, p.y, p.z], dtype=np.float32), yaw, orientation, height, local_ns))
        pair()

    def cloud(msg):
        # Keep both clocks. Factory navigation uses the source stamp for TF
        # and joints, while the legacy FAST-LIO bridge uses receipt time.
        scans.append((timestamp(msg), time.time_ns(), msg))
        pair()

    receive_pose = pose
    if factory:
        from unitree_go.msg import SportModeState
        pairs = HeightPairs(pose)

        def receive_pose(msg):
            pairs.add(0, timestamp(msg), msg)

        def receive_height(msg):
            ns = msg.stamp.sec*10**9 + msg.stamp.nanosec
            pairs.add(1, ns, msg.body_height)

        node.create_subscription(SportModeState, '/odommodestate', receive_height, qos_profile_sensor_data)
    node.create_subscription(PoseStamped, '/utlidar/robot_pose', receive_pose, qos_profile_sensor_data)
    node.create_subscription(PointCloud2, '/utlidar/cloud_deskewed', cloud, qos_profile_sensor_data)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    finally:
        node.destroy_node()


if __name__ == '__main__':
    serve()
