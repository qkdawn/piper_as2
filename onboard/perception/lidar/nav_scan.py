"""ROS transport for SCAN on the private navigation domain. No drive publisher."""
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import tempfile

import numpy as np
import yaml


def profile(root):
    # Inherit SCAN's geometry and speed limits from the upstream YAML files.
    result = {}
    for node, filename in [('scan_planner_node', 'planner'), ('closed_loop_controller', 'controllers')]:
        params = yaml.safe_load((root / (filename+'.yaml')).read_bytes())[node]['ros__parameters']
        if filename == 'planner':
            params.update({'fsm.navi_mode': 3, 'grid_map.frame_id': 'odom'})
        result['/as2_scan/'+node] = {'ros__parameters': params}
    finish = result['/as2_scan/closed_loop_controller']['ros__parameters']['finish_dist']
    if not math.isfinite(finish) or finish <= 0:
        raise ValueError('SCAN finish_dist must be a positive distance in metres')
    result['/as2_scan/scan_planner_node']['ros__parameters']['manager.finish_dist'] = finish
    return result


def double_cylinder_footprint(radius, offset, resolution):
    """Circumscribe the union of SCAN's overlapping discs in base_footprint."""
    if not (math.isfinite(radius) and 0 <= offset < radius and
            math.isfinite(resolution) and resolution > 0):
        raise ValueError('SCAN requires overlapping cylinders and positive costmap resolution')
    # Follow the exposed front arc between the two circle intersections.
    # Adjacent tangents meet outside the disc, with edges at most one cell long.
    angle = math.acos(-offset / radius)
    count = math.ceil(angle / (2 * math.atan(resolution / (2 * radius))))
    step = angle / count
    distance = radius / math.cos(step / 2)
    front = [[0., -math.sqrt(radius**2 - offset**2)]]
    for i in range(-count, count):
        theta = (i + .5) * step
        front.append([offset + distance * math.cos(theta), distance * math.sin(theta)])
    return front + [[-x, -y] for x, y in front]


def configure_nav2(config, root):
    """Keep FollowPath and its stop chain aligned with the SCAN tracker."""
    nodes = profile(root)
    planner = nodes['/as2_scan/scan_planner_node']['ros__parameters']
    maps = [config[name][name]['ros__parameters'] for name in ('global_costmap', 'local_costmap')]
    footprint = json.dumps(double_cylinder_footprint(
        planner['grid_map.double_cylinder_radius'], planner['grid_map.double_cylinder_offset'],
        min(layer['resolution'] for layer in maps)))
    for layer in maps:
        layer.update(footprint=footprint, footprint_padding=0.)
    tracker = nodes['/as2_scan/closed_loop_controller']['ros__parameters']
    vx, vy = tracker['max_vx'], tracker['max_vy']
    server = config['controller_server']['ros__parameters']
    smoother = config['velocity_smoother']['ros__parameters']
    server['FollowPath'] = {
        'plugin': 'as2::ScanController', 'max_speed': max(vx, vy),
        'cylinder_offset': planner['grid_map.double_cylinder_offset'],
        'goal_rotation': {'rotate_to_heading_angular_vel': tracker['max_vyaw'],
                          'max_angular_accel': smoother['max_accel'][2]},
    }
    # SCAN stops at finish_dist. A tighter checker would wait for a stopped robot.
    for checker in server['goal_checker_plugins']:
        server[checker]['xy_goal_tolerance'] = tracker['finish_dist']
    smoother['max_velocity'][:2] = [vx, vy]
    smoother['min_velocity'][1] = -vy


def environment():
    # Never inherit the Lyrical ABI or the public robot DDS domain.
    domain = int(os.environ['ROS_DOMAIN_ID'])
    if domain <= 0:
        raise ValueError('Private ROS domain required')
    return dict(PATH='/usr/bin:/bin', HOME=os.environ['HOME'], ROS_DOMAIN_ID=str(domain),
                RMW_IMPLEMENTATION='rmw_cyclonedds_cpp', OPENBLAS_NUM_THREADS='1',
                CYCLONEDDS_URI='<CycloneDDS><Domain><General><NetworkInterfaceAddress>lo</NetworkInterfaceAddress>'
                '<AllowMulticast>false</AllowMulticast></General><Discovery><ParticipantIndex>auto</ParticipantIndex>'
                '<MaxAutoParticipantIndex>64</MaxAutoParticipantIndex><Peers><Peer Address="127.0.0.1"/>'
                '</Peers></Discovery></Domain></CycloneDDS>')


class Scan:
    def __init__(self, node, buffer):
        from rclpy.qos import qos_profile_sensor_data
        from nav_msgs.msg import Odometry
        from sensor_msgs.msg import PointCloud2
        self.buffer = buffer
        self.latest = None
        self.body = node.create_publisher(Odometry, '/as2_scan/body_pose', 1)
        self.sensor = node.create_publisher(Odometry, '/as2_scan/sensor_pose', 1)
        self.cloud = node.create_publisher(PointCloud2, '/as2_scan/cloud', 1)
        node.create_subscription(Odometry, '/odom', self.odom, qos_profile_sensor_data)
        self.children = []
        root = Path(__file__).resolve().parent
        self.config = tempfile.NamedTemporaryFile(mode='w', suffix='.yaml')
        cfg = profile(root)
        yaml.safe_dump(cfg, self.config)
        self.config.flush()
        try:
            for topic in cfg:
                binary = root / topic.split('/')[-1]
                args = ['/bin/bash', '-ec', 'source /opt/ros/foxy/setup.bash; '
                        'export LD_LIBRARY_PATH="$PWD:$LD_LIBRARY_PATH"; exec "$@"', 'scan',
                        str(binary), '--ros-args', '--params-file', self.config.name,
                        '-r', '__ns:=/as2_scan']
                self.children.append(subprocess.Popen(args, env=environment(), cwd=root))
        except Exception:
            self.close()
            raise

    def odom(self, msg):
        if (msg.header.frame_id, msg.child_frame_id) != ('odom', 'base_footprint'):
            return
        msg.child_frame_id = 'base_link'
        msg.pose.pose.position.z = .4
        v, q = msg.twist.twist.linear, msg.pose.pose.orientation
        c, s = 1-2*(q.y*q.y+q.z*q.z), 2*(q.w*q.z+q.x*q.y)
        v.x, v.y = c*v.x-s*v.y, s*v.x+c*v.y
        self.body.publish(msg)

    def pump(self):
        from nav_msgs.msg import Odometry
        from rclpy.time import Time
        from sensor_msgs_py.point_cloud2 import create_cloud_xyz32
        from nav_sensors import rigid
        if any(p.poll() is not None for p in self.children):
            raise RuntimeError('SCAN child exited')
        if self.latest is None:
            return
        stamp, xyz = self.latest
        when = Time.from_msg(stamp)
        if not all(self.buffer.can_transform('odom', f, when) for f in ('base_footprint', 'body')):
            return
        base = self.buffer.lookup_transform('odom', 'base_footprint', when).transform
        t, q = base.translation, base.rotation
        m = rigid([t.x,t.y,t.z,q.x,q.y,q.z,q.w])
        sensor = self.buffer.lookup_transform('odom', 'body', when).transform
        msg = Odometry()
        msg.header.stamp, msg.header.frame_id, msg.child_frame_id = stamp, 'odom', 'body'
        p = msg.pose.pose.position
        p.x, p.y, p.z = sensor.translation.x, sensor.translation.y, sensor.translation.z
        msg.pose.pose.orientation = sensor.rotation
        points = np.empty(xyz.shape, dtype=np.float32)
        np.add(xyz @ m[:3,:3].T, m[:3,3], out=points)
        self.sensor.publish(msg)
        self.cloud.publish(create_cloud_xyz32(msg.header, points))
        self.latest = None

    def close(self):
        for p in self.children:
            if p.poll() is None:
                p.send_signal(signal.SIGINT)
        for p in self.children:
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.config.close()
