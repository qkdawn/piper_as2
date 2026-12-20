"""Passive navigation telemetry. No publishers or command clients."""
from datetime import datetime, timezone
import json
import math
import os
import secrets
import socket
import struct
import time
import weakref


# The Foxy publisher and the Lyrical bridge share the onboard monotonic clock.
# Use a separate, nonblocking Linux abstract socket so a slow observer cannot
# delay StopMove, consume a control reply or leave a socket file after restart.
MOVE = struct.Struct('!dddd')


def publication_observer():
    address = os.environ.get('AS2_NAV_DIAGNOSTICS')
    if not address:
        return None
    channel = None
    try:
        channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        channel.setblocking(False)
        channel.connect('\0' + address)
    except OSError:
        if channel is not None:
            channel.close()
        return None

    def record(values):
        try:
            channel.send(MOVE.pack(time.monotonic(), values['x'], values['y'], values['z']))
        except (OSError, KeyError, TypeError, struct.error):
            pass  # Telemetry is best effort, never retry a command.
    weakref.finalize(record, channel.close)
    return record


class MotionDiagnostics:
    def __init__(self):
        self.channel = None
        self.reset()

    def reset(self):
        self.running = False
        self.last = None
        self.reset_segment()

    def reset_segment(self):
        self.start = time.monotonic()
        self.samples = {}
        self.drive = None

    def close(self):
        if self.channel is not None:
            self.channel.close()
            self.channel = None
            os.environ.pop('AS2_NAV_DIAGNOSTICS', None)

    def attach(self, node):
        from geometry_msgs.msg import TwistStamped
        from rclpy.qos import qos_profile_sensor_data
        from std_msgs.msg import String
        for key, topic in [('nav', '/cmd_vel_nav'), ('smooth', '/cmd_vel')]:
            def receive(msg, stage=key):
                t = msg.twist
                self.velocity(stage, time.monotonic(), t.linear.x, t.linear.y, t.angular.z)
            node.create_subscription(TwistStamped, topic, receive, qos_profile_sensor_data)
        node.create_subscription(String, '/as2_nav/drive_state', self.authorization, 10)
        channel = None
        try:
            address = 'as2-nav-' + secrets.token_hex(16)
            channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            channel.bind('\0' + address)
            channel.setblocking(False)
            self.channel = channel
            os.environ['AS2_NAV_DIAGNOSTICS'] = address
        except OSError as exc:
            if channel is not None:
                channel.close()
            node.get_logger().warning(f'Move publication telemetry unavailable: {exc}')

    def velocity(self, stage, stamp, x, y, yaw):
        if stamp < self.start or not all(map(math.isfinite, (stamp, x, y, yaw))):
            return
        old = self.samples.get(stage, {})
        self.samples[stage] = dict(stamp=stamp, v=[x, y, yaw], count=old.get('count', 0)+1,
                                   nonzero=old.get('nonzero', 0)+int(any((x, y, yaw))))

    def authorization(self, msg):
        try:
            body = json.loads(msg.data)
        except ValueError:
            return
        if isinstance(body, dict) and isinstance(body.get('enabled'), bool):
            self.drive = dict(stamp=time.monotonic(), enabled=body['enabled'],
                              owner=body.get('taskid'), error=str(body.get('error') or '')[:160])

    def snapshot(self, phase, task, map_id):
        # Sending the next station within one patrol also enters starting.
        active = phase in ('starting', 'running')
        if active and not self.running:
            self.reset_segment()
            self.running = True
        if self.channel is not None:
            for _ in range(64):
                try:
                    packet = self.channel.recv(MOVE.size + 1)
                except OSError:
                    break
                if len(packet) == MOVE.size:
                    self.velocity('published', *MOVE.unpack(packet))
        now = time.monotonic()

        def sample(value):
            if not value:
                return None
            result = value.copy()
            result['age'] = round(max(0., now-result.pop('stamp')), 3)
            return result

        motion = {k: sample(self.samples.get(k)) for k in ('nav', 'smooth', 'published')}
        drive = sample(self.drive)
        if drive:
            owner = drive.pop('owner')
            drive['matched'] = bool(task and drive['enabled'] and task == owner)
        motion['drive'] = drive
        if self.running and not active:
            self.running = False
            self.last = dict(motion, phase=phase, mapId=map_id,
                             completedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        return dict(motion=motion, lastMotion=self.last)


# Keep unknown separate from clear. Quantize inflation only in the display copy.
_PALETTE = bytes([0] + [1]*49 + [2]*50 + [3] + [4]*155)


def encode_grid(grid):
    import base64
    import zlib
    w, h = grid.info.width, grid.info.height
    if not (0 < w <= 512 and 0 < h <= 512 and len(grid.data) == w*h):
        return None
    # Graded terrain creates many short runs. Preserve every display cell
    # and the existing WebRTC packet budget; retry only oversized frames.
    cells = bytes(grid.data).translate(_PALETTE)
    packed = zlib.compress(cells)
    if len(packed) > 5400:
        packed = zlib.compress(cells, zlib.Z_BEST_COMPRESSION)
    if len(packed) > 5400:
        return None
    return base64.b64encode(packed).decode('ascii')


def planar_pose(pose):
    p, q = pose.position, pose.orientation
    return p.x, p.y, math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))


def project_xy(transform, x, y):
    tx, ty, angle = transform
    c, s = math.cos(angle), math.sin(angle)
    return [round(tx+c*x-s*y, 4), round(ty+s*x+c*y, 4)]


class LocalView:
    """Read-only display of the costmap and MPPI output in the current map frame."""

    def __init__(self, node, buffer):
        from nav_msgs.msg import OccupancyGrid, Trajectory
        from rclpy.qos import qos_profile_sensor_data
        self.node, self.buffer = node, buffer
        self.grid = self.trajectory = None
        node.create_subscription(OccupancyGrid, '/local_costmap/costmap',
                                 lambda m: setattr(self, 'grid', m), qos_profile_sensor_data)
        node.create_subscription(Trajectory, '/controller_server/optimal_trajectory',
                                 lambda m: setattr(self, 'trajectory', m), qos_profile_sensor_data)

    def project(self, frame):
        from rclpy.time import Time
        if frame == 'map':
            return (0., 0., 0.)
        # Both odom layers use the latest localization correction, like the live robot marker.
        stamped = self.buffer.lookup_transform('map', frame, Time())
        t = stamped.transform
        q = t.rotation
        return (t.translation.x, t.translation.y,
                math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z)))

    def snapshot(self, goal):
        view = {}
        now = self.node.get_clock().now().nanoseconds
        for name, msg in [('grid', self.grid), ('trajectory', self.trajectory)]:
            if msg is None:
                continue
            try:
                stamp = msg.header.stamp
                age = (now - stamp.sec*10**9 - stamp.nanosec)/1e9
                if not 0 <= age < 2 or not msg.header.frame_id:
                    continue
                if name == 'trajectory' and (not goal or (stamp.sec, stamp.nanosec) < goal):
                    continue
                tf = self.project(msg.header.frame_id)
                if name == 'grid':
                    info = msg.info
                    x, y, yaw = planar_pose(info.origin)
                    cells = encode_grid(msg)
                    if not cells:
                        continue
                    layer = dict(origin=project_xy(tf, x, y), yaw=yaw+tf[2], res=info.resolution,
                                 w=info.width, h=info.height, cells=cells)
                else:
                    if not 2 <= len(msg.points) <= 128:
                        continue
                    layer = dict(points=[project_xy(tf, p.pose.position.x, p.pose.position.y)
                                         for p in msg.points])
                layer['age'] = round(age, 3)
                json.dumps(layer, allow_nan=False)
                view[name] = layer
            except Exception as exc:
                # A missing TF or malformed display packet must never block task feedback.
                self.node.get_logger().warning(f'Local display {name}: {exc}', throttle_duration_sec=10.)
        return view
