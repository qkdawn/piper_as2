"""Measured ROS input for the existing CMU stream and projection functions."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import subprocess
import numpy as np


ECHO_RADIUS_M = .165
ECHO_CENTER = 86
ECHO_SHAPE = (2 * ECHO_CENTER + 1,) * 3


def echo_cells(near):
    """Both calibration and runtime use the same 2 mm JT128 body grid."""
    return tuple((np.rint(near * 500).astype(int) + ECHO_CENTER).T)


def load_echo_mask(directory):
    path = Path(directory) / 'fixed_echoes.npz'
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as data:
        mask = data['mask']
    if mask.dtype != np.bool_ or mask.shape != ECHO_SHAPE:
        raise ValueError('Invalid JT128 fixed echo calibration')
    return mask


def filter_echoes(points, mask):
    """Mask only calibrated 2 mm cells in FAST-LIO body coordinates, before TF."""
    if mask is None:
        return points
    near = np.flatnonzero(np.einsum('ij,ij->i', points, points) < ECHO_RADIUS_M**2)
    keep = np.ones(len(points), dtype=bool)
    keep[near] = ~mask[echo_cells(points[near])]
    return points[keep]


class Terrain:
    def __init__(self, binary):
        self.child = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.frames = 0

    def compute(self, cloud, pose, bins=180):
        from recorded_obstacles import endpoints
        relative = cloud @ pose[:3, :3].T
        p = np.asarray(pose[:3, 3], dtype='<f8')
        frame = len(cloud).to_bytes(4, 'little') + p.tobytes() + (relative+p).astype('<f4').tobytes()
        self.child.stdin.write(frame)
        self.child.stdin.flush()
        height = np.frombuffer(self.child.stdout.read(4*len(cloud)), '<f4')
        if len(height) != len(cloud):
            raise RuntimeError('CMU stream ended before the measured scan')
        self.frames += 1
        yaw = np.arctan2(pose[1, 0], pose[0, 0])
        return endpoints(relative, height, yaw, bins, .08, 10., 6., (-.03, .065), (.065, .62))

    def close(self):
        self.child.terminate()
        self.child.wait()
        self.child.stdin.close()
        self.child.stdout.close()


def navigation_scan(points, transform):
    if __package__:
        from ros2_ws.src.as2_localization.as2_localization.scan_projection import project
    else:
        from scan_projection import project
    return project(points, transform, height=(.065, .62), distance=(.08, 15.),
                   self_box=(-.04, -.04, .04, .04), bins=180)


def serve():
    import rclpy
    from rclpy.time import Time
    from rclpy.qos import qos_profile_sensor_data
    from message_filters import Subscriber, TimeSynchronizer
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import PointCloud2, LaserScan
    from sensor_msgs_py.point_cloud2 import read_points_numpy, create_cloud_xyz32
    from std_msgs.msg import Header, String
    from geometry_msgs.msg import TransformStamped
    from tf2_ros import Buffer, TransformListener, TransformBroadcaster
    from nav_sensors import rigid, yaw
    directory = Path(__file__).resolve().parent
    echo_mask = load_echo_mask(directory)
    joint_filter = None
    joint_status = {}
    mount_file = directory / 'base_link_from_jt128.json'
    if mount_file.exists():
        from nav_self_filter import JointFilter
        joint_filter = JointFilter(directory, rigid(json.loads(mount_file.read_bytes())))
    terrain = Terrain(os.environ['AS2_NAV_CMU'])
    rclpy.init()
    node = rclpy.create_node('as2_nav_cmu')
    buffer = Buffer()
    _listener = TransformListener(buffer, node)
    tf = TransformBroadcaster(node)
    hits = node.create_publisher(PointCloud2, '/measured_hits', 5)
    floor = node.create_publisher(PointCloud2, '/measured_ground', 5)
    scan_depth = 5
    scan = node.create_publisher(LaserScan, '/scan', scan_depth)
    status = node.create_publisher(String, '/as2_nav/perception', 5)
    pool = ThreadPoolExecutor(1)
    pending = None
    scans = deque(maxlen=scan_depth)
    error = ''

    def pair(odom, cloud):
        nonlocal pending, error
        if pending is not None:
            return
        if (odom.header.frame_id.lstrip('/'), odom.child_frame_id.lstrip('/'), cloud.header.frame_id.lstrip('/')) != ('camera_init', 'body', 'body'):
            error = 'Unexpected measured FAST-LIO frames'
            return
        p, q = odom.pose.pose.position, odom.pose.pose.orientation
        pose = rigid([p.x, p.y, p.z, q.x, q.y, q.z, q.w])
        try:
            level = buffer.lookup_transform('lidar_odom', 'camera_init', Time()).transform
            t, r = level.translation, level.rotation
            pose = rigid([t.x, t.y, t.z, r.x, r.y, r.z, r.w]) @ pose
        except Exception as exc:
            error = 'Waiting for measured gravity reference: ' + str(exc)
            return
        points = read_points_numpy(cloud, field_names=('x', 'y', 'z'), skip_nans=False)
        if not len(points) or not np.isfinite(points).all():
            error = 'Invalid measured deskewed cloud'
            return
        stamp = cloud.header.stamp

        def compute():
            return stamp, pose, points, terrain.compute(points, pose)

        pending = pool.submit(compute)

    subscriptions = [Subscriber(node, Odometry, '/Odometry', qos_profile=qos_profile_sensor_data),
                     Subscriber(node, PointCloud2, '/cloud_registered_body', qos_profile=qos_profile_sensor_data)]
    synchronizer = TimeSynchronizer(subscriptions, 20)
    synchronizer.registerCallback(pair)

    def update():
        nonlocal pending, error, joint_status
        if pending is not None and pending.done():
            future, pending = pending, None
            try:
                stamp, pose, points, pair = future.result()
                t = TransformStamped()
                t.header.stamp = stamp
                t.header.frame_id, t.child_frame_id = 'lidar_odom', 'virtual_scan'
                t.transform.translation.x, t.transform.translation.y, t.transform.translation.z = map(float, pose[:3, 3])
                a = yaw(pose)
                t.transform.rotation.z, t.transform.rotation.w = math.sin(a/2), math.cos(a/2)
                tf.sendTransform(t)
                for pub, xy in zip((hits, floor), pair):
                    xyz = np.zeros((len(xy), 3), dtype=np.float32)
                    xyz[:, :2] = xy
                    pub.publish(create_cloud_xyz32(Header(stamp=stamp, frame_id='virtual_scan'), xyz))
                scans.append((stamp, points))
            except Exception as exc:
                error = str(exc)
        # The EKF can publish TF after the corresponding cloud. Never project
        # using a different timestamp or block the executor that receives TF.
        while scans:
            stamp, points = scans[0]
            if not buffer.can_transform('base_footprint', 'body', Time.from_msg(stamp)):
                if not buffer.can_transform('base_footprint', 'body', Time.from_msg(scans[-1][0])):
                    if len(scans) == scans.maxlen:
                        error = 'Waiting for base_footprint to body TF at scan time'
                    break
                scans.popleft()
                continue
            scans.popleft()
            try:
                calibrated = buffer.lookup_transform('base_footprint', 'body', Time.from_msg(stamp)).transform
                p, q = calibrated.translation, calibrated.rotation
                filtered = filter_echoes(points, echo_mask)
                if joint_filter is not None:
                    filtered, joint_status = joint_filter.filter(filtered, stamp.sec*10**9 + stamp.nanosec)
                    joint_status['stamp'] = stamp.sec*10**9 + stamp.nanosec
                values = navigation_scan(filtered, rigid([p.x, p.y, p.z, q.x, q.y, q.z, q.w]))
                msg = LaserScan()
                msg.header = Header(stamp=stamp, frame_id='base_footprint')
                for name, value in values.items():
                    setattr(msg, name, value.tolist() if isinstance(value, np.ndarray) else float(value))
                scan.publish(msg)
                error = ''
            except Exception as exc:
                error = str(exc)
        status.publish(String(data=json.dumps(dict(frames=terrain.frames, error=error, joints=joint_status))))

    _timer = node.create_timer(.02, update)
    try:
        rclpy.spin(node)
    finally:
        if joint_filter is not None:
            joint_filter.close()
        terrain.close()
        pool.shutdown(wait=True, cancel_futures=True)
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    serve()
