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
        self.collision = None
        self.last = None
        self.reset_segment()

    def reset_segment(self):
        # CollisionMonitor reports changes only, including between tasks.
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
        from nav2_msgs.msg import CollisionMonitorState
        from rclpy.qos import qos_profile_sensor_data
        from std_msgs.msg import String
        for key, topic in [('nav', '/cmd_vel_nav'), ('smooth', '/cmd_vel_smoothed'),
                           ('output', '/cmd_vel')]:
            def receive(msg, stage=key):
                t = msg.twist
                self.velocity(stage, time.monotonic(), t.linear.x, t.linear.y, t.angular.z)
            node.create_subscription(TwistStamped, topic, receive, qos_profile_sensor_data)
        node.create_subscription(CollisionMonitorState, '/collision_monitor_state',
                                 self.protection, qos_profile_sensor_data)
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

    def protection(self, msg):
        actions = ('none', 'stop', 'slowdown', 'approach', 'limit')
        action = actions[msg.action_type] if 0 <= msg.action_type < len(actions) else 'unknown'
        self.collision = dict(stamp=time.monotonic(), action=action, zone=msg.polygon_name)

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

        motion = {k: sample(self.samples.get(k)) for k in ('nav', 'smooth', 'output', 'published')}
        drive = sample(self.drive)
        if drive:
            owner = drive.pop('owner')
            drive['matched'] = bool(task and drive['enabled'] and task == owner)
        motion.update(drive=drive, collision=sample(self.collision))
        if self.running and not active:
            self.running = False
            self.last = dict(motion, phase=phase, mapId=map_id,
                             completedAt=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        return dict(motion=motion, lastMotion=self.last)
