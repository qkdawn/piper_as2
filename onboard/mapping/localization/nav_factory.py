"""Bridge measured factory poses and paired body scans into the navigation domain."""
import json
import os
from pathlib import Path
import subprocess

import numpy as np

if __package__:
    from .nav_sensors import rigid, yaw
    from .nav_localization import planar
else:
    from nav_sensors import rigid, yaw
    from nav_localization import planar


class FactoryFrames:
    """Keep the local odom origin fixed. Only the map matcher owns map -> odom."""

    def __init__(self, mount, base_from_sensor):
        self.offset = base_from_sensor[:3, 3].copy()
        self.mount = mount
        self.origin = None

    def convert(self, values, body_height, level=None):
        if not np.isfinite(body_height) or body_height <= 0:
            raise ValueError("Missing factory body height")
        raw = rigid(values)
        flat = planar(*raw[:2, 3], yaw(raw))
        if self.origin is None:
            self.origin = np.linalg.inv(flat)
        base = self.origin @ flat
        # robot_pose.z already canceled the cloud's odom datum in leveled().
        # odom -> lidar_odom contributes the nominal standing height once.
        # Express the measured ray origin relative to that fixed reference.
        sensor = self.mount.copy()
        sensor[:3, :3] = flat[:3, :3].T @ raw[:3, :3] @ self.mount[:3, :3]
        sensor[2, 3] = body_height + raw[2, :3] @ self.offset - self.mount[2, 3]
        points = None
        if level is not None:
            offset = [*self.mount[:2, 3], 0.]
            points = ((level-offset) @ sensor[:3, :3]).astype('<f4')
        return base, base @ sensor, points


def serve():
    import rclpy
    from rclpy.time import Time
    from geometry_msgs.msg import TransformStamped
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import PointCloud2
    from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
    from std_msgs.msg import Header, Int64
    from rclpy.qos import QoSProfile, DurabilityPolicy
    from nav_clock import SensorClock
    from tf2_ros import TransformBroadcaster, StaticTransformBroadcaster
    from nav_reference import quaternion
    from nav_deskew import HEADER, POSE, factory_mode

    if not factory_mode():
        raise ValueError('Expected AS2_NAV_ODOMETRY=robot_pose')
    mount = rigid(json.loads(os.environ['AS2_NAV_BASE_FROM_BODY']))
    extrinsic = Path(__file__).with_name('base_link_from_factory_body.json')
    frames = FactoryFrames(mount, rigid(json.loads(extrinsic.read_bytes())))
    rclpy.init()
    node = rclpy.create_node('as2_factory_odom')
    clock = SensorClock()
    offset = node.create_publisher(Int64, '/as2_nav/factory_offset_ns',
                                   QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    odom = node.create_publisher(Odometry, '/as2_nav/factory_odom', 10)
    raw_poses = node.create_publisher(Odometry, '/as2_nav/vendor_pose', 5)
    poses = node.create_publisher(Odometry, '/as2_nav/deskew_pose', 5)
    clouds = node.create_publisher(PointCloud2, '/as2_nav/deskew_body', 5)
    static = StaticTransformBroadcaster(node)
    tf = TransformBroadcaster(node)
    reference = TransformStamped()
    reference.header = Header(frame_id='odom', stamp=node.get_clock().now().to_msg())
    reference.child_frame_id = 'lidar_odom'
    reference.transform.translation.z = float(mount[2, 3])
    reference.transform.rotation.w = 1.
    static.sendTransform(reference)

    def message(matrix, parent, child, stamp):
        msg = Odometry(header=Header(frame_id=parent, stamp=stamp), child_frame_id=child)
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        p.x, p.y, p.z = map(float, matrix[:3, 3])
        q.x, q.y, q.z, q.w = map(float, quaternion(matrix))
        return msg

    launcher = Path(__file__).with_name('navigation_frontend.sh')
    reader = subprocess.Popen(['/bin/bash', str(launcher), 'deskew'], stdout=subprocess.PIPE)
    stream = reader.stdout
    try:
        while rclpy.ok():
            packet = stream.read(HEADER.size)
            if not packet:
                raise RuntimeError('Factory pose reader exited')
            received, source_ns, count = HEADER.unpack(packet)
            *values, body_height = POSE.unpack(stream.read(POSE.size))
            level = np.frombuffer(stream.read(count*12), '<f4').reshape(count, 3) if count else None
            base, sensor, points = frames.convert(values, body_height, level)
            # The reader always sends poses before their interpolated cloud.
            # Anchor once, preserving factory intervals despite deskew latency.
            first = clock.offset is None
            stamp = Time(nanoseconds=clock.translate_ns(source_ns, received)).to_msg()
            if first:
                offset.publish(Int64(data=clock.offset))
            body = message(sensor, 'lidar_odom', 'body', stamp)
            if count:
                raw_poses.publish(message(rigid(values), 'utlidar_odom', 'utlidar_body', stamp))
                poses.publish(body)
                clouds.publish(create_cloud_xyz32(Header(frame_id='body', stamp=stamp), points))
            else:
                # PoseStamped has no covariance or twist. The existing EKF
                # consumes only planar pose and provides filtered /odom twist.
                odom.publish(message(base, 'odom', 'base_footprint', stamp))
                t = TransformStamped(header=body.header, child_frame_id='body')
                t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = map(float, sensor[:3, 3])
                t.transform.rotation = body.pose.pose.orientation
                tf.sendTransform(t)
    except KeyboardInterrupt:
        pass
    finally:
        stream.close()
        reader.terminate()
        reader.wait()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    serve()
