"""Nav2 action adapter over the existing AS2 uSLAM string channel.

This adapter does not start navigation, publish velocity or load a map. The
onboard launch owns sensors, localization, Nav2 configuration and map identity.
"""
import json
import math
import os
import secrets
from collections import deque


def checked_waypoints(points, free_heading):
    def finite(value):
        return type(value) in (float, int) and math.isfinite(value)

    if not isinstance(points, list) or not points:
        raise ValueError('请选择巡检点，或先开始任务以记录返航点')
    for p in points:
        if not isinstance(p, (list, tuple)) or len(p) != 3:
            raise ValueError('巡检点需要地图坐标 x、y 和朝向')
        if not all(finite(x) for x in p[:2]):
            raise ValueError('巡检坐标无效')
        if p[2] is not None and not finite(p[2]):
            raise ValueError('巡检朝向无效')
        if p[2] is None and not free_heading:
            raise ValueError('机载 Nav2 尚未配置自由朝向行为树')
    return [list(p) for p in points]


class Patrol:
    """Sequential user stations using an injected native action transport."""
    def __init__(self, transport, send, map_id, drive=None):
        self.drive, self.drive_task = drive, None
        self.transport, self.send, self.map_id = transport, send, map_id
        self.epoch = secrets.token_hex(8)
        self.phase, self.error = 'idle', ''
        self.home = None
        self.clear_route()
        self.handle, self.pending = None, False
        self.ack = None
        self.task_map = None
        self.seen = deque(maxlen=64)
        self.feedback = {}

    def clear_route(self):
        self.waypoints, self.index = [], 0
        self.loops, self.return_home = 1, False
        self.transport.path = []

    def gate(self, op):
        if self.drive and self.drive_task:
            self.drive(dict(op=op, taskid=self.drive_task))

    @property
    def active(self):
        return self.phase in ('running', 'starting')

    @property
    def total(self):
        return len(self.waypoints) * self.loops + int(self.return_home)

    def snapshot(self):
        pose, current = self.transport.pose(), self.map_id()
        same_map = bool(current and current == self.task_map)
        route = self.waypoints if same_map else []
        if same_map and self.return_home:
            route = [*route, self.home]
        return dict(epoch=self.epoch, ack=self.ack, phase=self.phase, error=self.error,
                    available=bool(current and pose is not None and self.transport.ready()),
                    mapId=current, frame='map', pose=pose, home=self.home if same_map else None,
                    waypoints=route, completed=self.index if route else 0,
                    total=self.total if route else 0, loops=self.loops if route else 1,
                    returnHome=bool(route and self.return_home),
                    feedback=self.feedback if route else {},
                    path=self.transport.path if same_map and self.phase == 'running' else [],
                    cancelling=self.pending, freeHeading=bool(self.transport.free_heading))

    def report(self):
        self.send('AS2NAV '+json.dumps(self.snapshot(), allow_nan=False))

    def command(self, text):
        if text.startswith('"'):
            try: text = json.loads(text)
            except ValueError: return
        if not isinstance(text, str) or not text.startswith('as2nav/'):
            return
        data = None
        try:
            data = json.loads(text[7:])
            if not isinstance(data, dict): raise ValueError('导航请求格式错误')
            if data.get('op') == 'status':
                return self.report()
            key = data.get('id')
            if not isinstance(key, str) or not key: raise ValueError('缺少导航请求编号')
            if data.get('epoch') != self.epoch: raise ValueError('导航服务已重启，请刷新状态')
            if key in self.seen:
                self.ack = key
                return self.report()
            self.error = ''
            self.dispatch(data)
            self.seen.append(key)
            self.ack = key
        except (ValueError, TypeError, KeyError) as exc:
            self.ack = data.get('id') if isinstance(data, dict) else None
            self.error = str(exc)
        self.report()

    def dispatch(self, data):
        op = data['op']
        if op in ('pause', 'stop'):
            if op == 'pause' and not self.active:
                raise ValueError('当前没有可暂停的任务')
            self.gate(op)
            # A send_goal response can still be in flight without a handle.
            # Retain ownership until rejection or the cancelled goal's result.
            if self.phase == 'starting': self.pending = True
            self.phase = 'paused' if op == 'pause' else 'stopped'
            if op == 'stop': self.clear_route()
            if self.handle is not None:
                self.pending = True
                self.transport.cancel(self.handle, self.cancelled)
            return
        if self.pending or self.phase == 'starting':
            raise ValueError('正在处理导航请求，请等待确认')
        if op == 'resume':
            if self.phase not in ('paused', 'failed') or self.index >= self.total:
                raise ValueError('没有可继续的任务')
        elif op in ('start', 'return'):
            self.replace_route(data)
        else:
            raise ValueError('不支持的导航操作')
        self.issue()

    def replace_route(self, data):
        """Check the entire replacement before changing the task or drive owner."""
        op = data['op']
        loops = data.get('loops', 1) if op == 'start' else 1
        if type(loops) is not int or loops < 1:
            raise ValueError('巡检圈数必须为正整数')
        if self.active:
            raise ValueError('请先暂停当前任务')
        current = self.map_id()
        if not current or data.get('mapId') != current:
            raise ValueError('任务地图与机载定位地图不一致')
        if op == 'return' and (self.home is None or self.task_map != current):
            raise ValueError('当前地图没有返航点，请先开始巡检')
        points = [self.home] if op == 'return' else data['waypoints']
        points = checked_waypoints(points, self.transport.free_heading)
        pose = self.transport.pose()
        if not self.transport.ready() or pose is None:
            raise ValueError('等待机载 Nav2 和地图定位就绪')

        self.drive_task = secrets.token_hex(16)
        self.waypoints, self.index = points, 0
        self.loops = loops
        self.return_home = op == 'start' and data.get('returnPose') is not None
        self.task_map = current
        if op == 'start':
            self.home = list(pose)

    def issue(self):
        current = self.map_id()
        if not current or current != self.task_map or not self.transport.ready() or self.transport.pose() is None:
            self.phase, self.error = 'failed', '机载定位或导航服务不可用'
            return
        self.phase, self.feedback = 'starting', {}
        self.transport.path = []
        if self.return_home and self.index == self.total - 1:
            goal = self.home
        else:
            goal = self.waypoints[self.index % len(self.waypoints)]
        self.transport.start(goal, self.accepted, self.finished, self.update_feedback)

    def accepted(self, handle):
        self.handle = handle
        if handle is None:
            self.pending = False
            if self.phase not in ('paused', 'stopped'):
                self.phase, self.error = 'failed', 'Nav2 拒绝任务'
                self.gate('stop')
        elif self.phase in ('paused', 'stopped'):
            self.pending = True
            self.transport.cancel(handle, self.cancelled)
        else:
            self.phase = 'running'
            self.gate('enable')
        self.report()

    def cancelled(self, accepted):
        if not accepted:
            self.phase, self.error = 'failed', 'Nav2 未确认取消，请检查机载状态'
        self.report()

    def finished(self, status, code, message):
        self.handle = None
        if self.pending or self.phase in ('paused', 'stopped'):
            self.pending = False
            return self.report()
        if status != 4 or code:
            self.phase, self.error = 'failed', message or f'Nav2 状态 {status}，错误 {code}'
        else:
            self.index += 1
            if self.index == self.total: self.phase = 'arrived'
            else: self.issue()
        if self.phase in ('arrived', 'failed'):
            self.gate('stop')
        self.report()

    def update_feedback(self, data):
        self.feedback = data

    def close(self):
        self.dispatch({'op':'stop'})


class Navigation(Patrol):
    """Attach to an existing spinning rclpy node and String bridge sender."""
    def __init__(self, node, send, map_id):
        from std_msgs.msg import String
        from nav_diagnostics import MotionDiagnostics
        output = node.create_publisher(String, '/as2_nav/task_control', 1)
        super().__init__(RosTransport(node), send, map_id,
                         lambda cmd: output.publish(String(data=json.dumps(cmd))))
        self.maps = None
        self.diagnostics = MotionDiagnostics()
        self.diagnostics.attach(node)
        self.timer = node.create_timer(.5, self.report)

    def snapshot(self):
        runtime = self.maps.snapshot() if self.maps else None
        data = super().snapshot()
        data.update(self.diagnostics.snapshot(self.phase, self.drive_task, self.task_map))
        from nav_calibration import load
        try:
            values, source = load()
            data.update(frameCalibration=values, frameCalibrationSource=source)
        except (ValueError, KeyError, OSError) as exc:
            data.update(frameCalibration=None, frameCalibrationError=str(exc), available=False)
        if runtime:
            data.update(candidateMapId=runtime.get('candidateMapId'), upload=runtime.get('upload'),
                        runtime=runtime.get('runtime'))
            if self.phase in ('idle', 'stopped', 'arrived') and runtime['phase'] != 'ready':
                data.update(phase=runtime['phase'], available=False)
            if runtime.get('error'):
                data.update(error=runtime['error'], available=False)
        return data

    def dispatch(self, data):
        op = data['op']
        if op not in ('configure_frames', 'map_begin', 'map_chunk', 'map_commit'):
            return super().dispatch(data)
        if self.active or self.pending:
            change = '修改安装参数' if op == 'configure_frames' else '切换地图'
            raise ValueError('请先暂停巡检，再' + change)
        if op == 'configure_frames':
            if self.maps and self.maps.upload:
                raise ValueError('请等待地图传输完成')
            from nav_calibration import save
            try:
                save(data['transform'])
                if self.maps:
                    self.maps.reload()
            except OSError as exc:
                raise ValueError('安装参数保存或重新加载失败：' + str(exc)) from exc
            return

        if not self.maps:
            raise ValueError('机载地图启动服务未配置')
        self.maps.command(data)
        if op == 'map_commit':
            self.diagnostics.reset()
            if data['mapId'] != self.task_map:
                self.home, self.task_map = None, None
                self.clear_route()
                self.phase = 'idle'
        self.error = ''


class RosTransport:
    def __init__(self, node):
        from nav2_msgs.action import NavigateToPose
        from rclpy.action import ActionClient
        from tf2_ros import Buffer, TransformListener
        from nav_msgs.msg import Path as RosPath
        self.path = []
        self.goal_stamp = None
        self.path_sub = node.create_subscription(RosPath, '/plan', self.plan, 5)
        self.node, self.action = node, NavigateToPose
        self.client = ActionClient(node, NavigateToPose, '/navigate_to_pose')
        self.buffer = Buffer()
        self.listener = TransformListener(self.buffer, node)
        self.free_heading = os.environ.get('AS2_NAV_FREE_BT', '')

    def ready(self):
        return self.client.server_is_ready()

    def pose(self):
        from rclpy.time import Time
        from tf2_ros import TransformException
        try:
            t = self.buffer.lookup_transform('map', 'base_footprint', Time()).transform
            q = t.rotation
            return [t.translation.x, t.translation.y,
                    math.atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z))]
        except TransformException:
            return None

    def plan(self, msg):
        # /plan can still deliver messages queued for the previous station.
        stamp = msg.header.stamp
        if self.goal_stamp is None or (stamp.sec, stamp.nanosec) < self.goal_stamp:
            return
        self.path = [[p.pose.position.x, p.pose.position.y] for p in msg.poses] if msg.header.frame_id == 'map' else []

    def start(self, point, accepted, finished, feedback):
        request = self.action.Goal()
        request.pose.header.frame_id = 'map'
        request.pose.header.stamp = self.node.get_clock().now().to_msg()
        stamp = request.pose.header.stamp
        self.goal_stamp = (stamp.sec, stamp.nanosec)
        p = request.pose.pose
        p.position.x, p.position.y = map(float, point[:2])
        yaw = point[2]
        if yaw is None:
            request.behavior_tree = self.free_heading
            yaw = self.pose()[2]
        p.orientation.z, p.orientation.w = math.sin(yaw/2), math.cos(yaw/2)
        def on_feedback(msg):
            f = msg.feedback
            feedback(dict(distanceRemaining=f.distance_remaining, recoveries=f.number_of_recoveries))
        def on_response(future):
            try: handle = future.result()
            except Exception as exc:
                self.node.get_logger().error(f"Nav2 请求失败 — {exc}")
                accepted(None)
                return
            if not handle.accepted:
                return accepted(None)
            accepted(handle)
            def result(done):
                try:
                    r = done.result()
                    finished(r.status, getattr(r.result, 'error_code', 0), getattr(r.result, 'error_msg', ''))
                except Exception as exc:
                    finished(0, -1, str(exc))
            handle.get_result_async().add_done_callback(result)
        self.client.send_goal_async(request, feedback_callback=on_feedback).add_done_callback(on_response)

    def cancel(self, handle, callback):
        def done(future):
            try: callback(bool(future.result().goals_canceling))
            except Exception: callback(False)
        handle.cancel_goal_async().add_done_callback(done)


def serve():
    """Separate optional ROS process. Mapping is unaffected if Nav2 is absent."""
    import rclpy
    from std_msgs.msg import String
    from rclpy.qos import qos_profile_sensor_data
    rclpy.init()
    node = rclpy.create_node('as2_navigation_bridge')
    sender = node.create_publisher(String, '/uslam/server_log', 10)
    from pathlib import Path
    from nav_runtime import MapRuntime
    from nav_stack import StackLauncher
    maps = MapRuntime(Path(os.environ.get('AS2_HOME', str(Path.home()/'as2_platform')))/'maps/nav',
                      StackLauncher(node))
    adapter = Navigation(node, lambda text: sender.publish(String(data=text)),
                         lambda: maps.active_map_id)
    adapter.maps = maps
    node.create_subscription(String, '/uslam/client_command',
                             lambda msg: adapter.command(msg.data), qos_profile_sensor_data)
    try:
        rclpy.spin(node)
    finally:
        adapter.close()
        maps.close()
        adapter.diagnostics.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    serve()
