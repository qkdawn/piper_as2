"""Nav2 action adapter over the existing AS2 uSLAM string channel.

Patrol owns the task and drive authorization. RosTransport owns Nav2 messages;
MapRuntime owns the active map and navigation stack.
"""
import json
import math
import os
import secrets
from collections import deque
from time import sleep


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


class Route:
    """One copy of the stations, plus at most one final trip home."""
    def __init__(self, points=None, loops=1, return_to=None):
        self.points = points or []
        self.loops = loops
        self.return_to = return_to
        self.completed = 0

    @property
    def total(self):
        return len(self.points) * self.loops + int(self.return_to is not None)

    @property
    def target(self):
        if self.completed >= self.total:
            return None
        if self.return_to is not None and self.completed == self.total - 1:
            return self.return_to
        return self.points[self.completed % len(self.points)]

    def snapshot(self):
        returning = self.return_to is not None
        points = [*self.points, self.return_to] if returning else self.points
        return dict(waypoints=points, completed=self.completed, total=self.total,
                    loops=self.loops, returnHome=returning)


def view_packets(key, payload):
    import base64
    import zlib
    encoded = base64.b64encode(zlib.compress(payload, 1)).decode('ascii')
    size = 12000
    total = math.ceil(len(encoded)/size)
    for i in range(total):
        yield f"AS2VIEW {key} {i} {total} "+encoded[i*size:(i+1)*size]


class DisplaySender:
    """One pending overlay and one demand for the next sensor sample, never a FIFO."""
    def __init__(self, node, send, encode_cloud):
        from threading import Condition, Thread
        self.node, self.send, self.encode_cloud = node, send, encode_cloud
        self.changed = Condition()
        self.closed = False
        self.map_id = self.overlay = self.ticket = self.cloud = self.last = None
        self.worker = Thread(target=self.run, name="navigation-display", daemon=True)
        self.worker.start()

    def bind(self, map_id):
        with self.changed:
            if map_id != self.map_id:
                self.map_id = map_id
                self.overlay = self.ticket = self.cloud = self.last = None

    def observe(self, msg):
        with self.changed:
            self.cloud = msg
            if self.ticket:
                self.changed.notify()

    def request(self, key, map_id):
        if not isinstance(key, str) or len(key) != 32 or any(c not in '0123456789abcdef' for c in key):
            return
        with self.changed:
            if map_id and map_id == self.map_id:
                self.ticket = key
                self.changed.notify()

    def submit(self, key, layers):
        with self.changed:
            self.overlay = key, layers
            self.changed.notify()

    def close(self):
        with self.changed:
            self.closed = True
            self.changed.notify()
        self.worker.join()

    def run(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.closed or self.overlay or
                    (self.ticket and self.cloud is not None and self.cloud is not self.last))
                if self.closed:
                    return
                scope = self.map_id
                if self.overlay:
                    key, layers = self.overlay
                    self.overlay = None
                else:
                    key, layers, msg = self.ticket, None, self.cloud
                    self.ticket, self.last = None, msg
            try:
                if layers is None:
                    payload = self.encode_cloud(msg, self.node.get_clock().now().nanoseconds)
                    if not payload:
                        continue
                else:
                    payload = json.dumps(layers, allow_nan=False, separators=(',', ':')).encode()
                for packet in view_packets(key, payload):
                    if self.closed or scope != self.map_id:
                        break
                    self.send(packet)
                    # Spread display bursts across DDS dispatches without sleeping the ROS executor.
                    sleep(.002)
            except Exception as exc:
                self.node.get_logger().warning(f'Local display: {exc}', throttle_duration_sec=10.)


class Patrol:
    """Sequential user stations using an injected native action transport."""
    def __init__(self, transport, send, map_id, drive=None):
        self.display = self.maps = None
        self.drive, self.drive_task = drive, None
        self.transport, self.send, self.map_id = transport, send, map_id
        self.epoch = secrets.token_hex(8)
        self.phase, self.error = 'idle', ''
        self.home = None
        self.clear_route()
        self.goal_token = self.handle = None
        self.ack = None
        self.task_map = None
        self.seen = deque(maxlen=64)

    def clear_route(self):
        self.route = Route()
        self.feedback = {}

    def gate(self, op):
        if self.drive and self.drive_task:
            self.drive(dict(op=op, taskid=self.drive_task))

    @property
    def active(self):
        return self.phase in ('running', 'starting')

    @property
    def pending(self):
        # An interrupted goal is still ours until rejection or a terminal result.
        return self.goal_token is not None and not self.active

    def snapshot(self):
        pose, current = self.transport.pose(), self.map_id()
        if not current or pose is None or not all(map(math.isfinite, pose)):
            pose = None
        same_map = bool(current and current == self.task_map)
        path = self.transport.path if same_map and self.phase == 'running' else []
        route = self.route if same_map else Route()
        return dict(epoch=self.epoch, ack=self.ack, phase=self.phase, error=self.error,
                    available=bool(current and pose is not None and self.transport.ready()),
                    mapId=current, frame='map', pose=pose, home=self.home if same_map else None,
                    feedback=self.feedback if route.points else {},
                    path=path,
                    cancelling=self.pending, freeHeading=bool(self.transport.free_heading),
                    **route.snapshot())

    def report(self):
        data = self.snapshot()
        view = data.get('localView', {})
        layers = {k: view.pop(k) for k in ('occupied', 'inflated', 'attempts') if k in view}
        output = self.display
        if output:
            output.bind(data.get('mapId') if 'localView' in data else None)
            if output.map_id:
                data['cloudPull'] = 'delta16cm'
        if layers or data.get('cloudPull'):
            data['viewId'] = secrets.token_hex(8)
        self.send('AS2NAV '+json.dumps(data, allow_nan=False, separators=(',', ':')))
        if layers:
            output.submit(data['viewId'], layers)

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
                if 'historyId' in data:
                    history = getattr(self.maps.runtime, 'accumulation', None) if self.maps else None
                    if history and data.get('epoch') == self.epoch:
                        history.request(data['historyId'], data.get('odomSession'), self.send, view_packets)
                    return
                if 'cloudId' in data:
                    if self.display and data.get('epoch') == self.epoch:
                        self.display.request(data['cloudId'], data.get('mapId'))
                    return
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
            # Stop can supersede pause while the same cancel request is in flight.
            cancel = self.handle is not None and self.phase in ('running', 'failed')
            self.gate(op)
            self.phase = 'paused' if op == 'pause' else 'stopped'
            if op == 'stop':
                self.clear_route()
            if cancel:
                self.cancel_goal()
            return
        if self.pending or self.phase == 'starting':
            raise ValueError('正在处理导航请求，请等待确认')
        if op == 'resume':
            if self.phase not in ('paused', 'failed') or self.route.target is None:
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
        self.task_map = current
        if op == 'start':
            self.home = list(pose)
        return_to = self.home if op == 'start' and data.get('returnPose') is not None else None
        self.route = Route(points, loops, return_to)

    def for_goal(self, callback):
        # A resume or a new station can reuse both drive_task and waypoint index.
        # Even a late cancellation response must be scoped to the original request.
        token = self.goal_token

        def receive(*args):
            if self.goal_token is token:
                callback(*args)
        return receive

    def issue(self):
        self.feedback = {}
        current = self.map_id()
        if not current or current != self.task_map or not self.transport.ready() or self.transport.pose() is None:
            self.end_route('机载定位或导航服务不可用')
            return
        self.phase = 'starting'
        self.goal_token = object()
        self.transport.start(self.route.target, self.for_goal(self.accepted),
                             self.for_goal(self.finished), self.for_goal(self.update_feedback))

    def accepted(self, handle):
        if self.handle is not None:
            return
        self.handle = handle
        if handle is None:
            self.goal_token = None
            if self.active:
                self.end_route('Nav2 拒绝任务')
        elif self.pending:
            self.cancel_goal()
        else:
            self.phase = 'running'
            self.gate('enable')
        self.report()

    def cancel_goal(self):
        self.transport.cancel(self.handle, self.for_goal(self.cancelled))

    def cancelled(self, accepted):
        if not accepted:
            self.phase, self.error = 'failed', 'Nav2 未确认取消，请检查机载状态'
        self.report()

    def end_route(self, error):
        if self.active:
            self.gate('stop')
        self.phase = 'failed' if error else 'arrived'
        self.error = error

    def finished(self, error):
        self.goal_token = self.handle = None
        if self.active:
            if not error:
                self.route.completed += 1
            if error or self.route.target is None:
                self.end_route(error)
            else:
                self.issue()
        self.report()

    def update_feedback(self, data):
        if self.active:
            self.feedback = data

    def close(self):
        self.dispatch({'op':'stop'})


class Navigation(Patrol):
    """Attach to an existing spinning rclpy node and String bridge sender."""
    def __init__(self, node, send, map_id):
        from std_msgs.msg import String
        from nav_diagnostics import MotionDiagnostics, LocalView, cloud_layer
        output = node.create_publisher(String, '/as2_nav/task_control', 1)
        super().__init__(RosTransport(node), send, map_id,
                         lambda cmd: output.publish(String(data=json.dumps(cmd))))
        self.relocalize_pub = node.create_publisher(String, '/as2_nav/relocalize', 1)
        self.relocalizing = None
        self.diagnostics = MotionDiagnostics()
        self.diagnostics.attach(node)
        self.display = DisplaySender(node, send, cloud_layer)
        self.local_view = LocalView(node, self.transport.buffer, self.display.observe)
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
            if self.relocalizing:
                stack, request_id = self.relocalizing
                loc = (runtime.get('runtime') or {}).get('localization') or {}
                if stack is not self.maps.runtime or (
                        loc.get('relocalizationId') == request_id and loc.get('localized')):
                    self.relocalizing = None
                elif runtime['phase'] != 'error':
                    data.update(phase='localizing', pose=None, available=False, path=[])
                    if loc.get('error'):
                        data['error'] = loc['error']
        if data.get('mapId') and data.get('pose') and data.get('available'):
            goal = self.transport.goal_stamp if data['phase'] == 'running' else None
            data['localView'] = self.local_view.snapshot(goal)
            history = getattr(self.maps.runtime, 'accumulation', None) if self.maps else None
            if history:
                history.describe(data['localView'])
        return data

    def request_relocalization(self, data):
        from std_msgs.msg import String
        if self.phase in ('running', 'starting') or self.pending:
            raise ValueError('请先停止导航，再全局重定位')
        if not self.maps or self.maps.upload or not self.maps.runtime or (
                not data.get('mapId') or data['mapId'] != self.maps.runtime_map_id):
            raise ValueError('请先加载所选地图')
        if not self.relocalize_pub.get_subscription_count():
            raise ValueError('机载定位服务尚未连接')
        self.relocalizing = (self.maps.runtime, data['id'])
        self.home = None
        self.relocalize_pub.publish(String(data=data['mapId'] + '/' + data['id']))

    def dispatch(self, data):
        if data['op'] == 'relocalize':
            return self.request_relocalization(data)
        if self.relocalizing and data['op'] in ('start', 'return', 'resume'):
            raise ValueError('正在全局重定位')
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


class RosTransport:
    """Translate Nav2 responses into acceptance, feedback and a single terminal error string."""
    SUCCEEDED = 4  # action_msgs/GoalStatus.STATUS_SUCCEEDED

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
        # A delayed replan for the same station must not replace a newer path.
        self.goal_stamp = (stamp.sec, stamp.nanosec)
        self.path = []
        if msg.header.frame_id != 'map' or not msg.poses:
            return
        points = [[p.pose.position.x, p.pose.position.y] for p in msg.poses]
        if not all(math.isfinite(x) and math.isfinite(y) for x, y in points):
            return
        self.path = points

    @classmethod
    def result_error(cls, future):
        try:
            result = future.result()
            code = getattr(result.result, 'error_code', 0)
            if result.status == cls.SUCCEEDED and not code:
                return ''
            return getattr(result.result, 'error_msg', '') or f'Nav2 状态 {result.status}，错误 {code}'
        except Exception as exc:
            return str(exc) or 'Nav2 结果读取失败'

    def start(self, point, accepted, finished, feedback):
        self.path = []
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
            pose = self.pose()
            if pose is None:
                return accepted(None)
            yaw = pose[2]
        p.orientation.z, p.orientation.w = math.sin(yaw/2), math.cos(yaw/2)

        def on_feedback(msg):
            f = msg.feedback
            feedback(dict(distanceRemaining=f.distance_remaining, recoveries=f.number_of_recoveries))

        def on_response(future):
            try:
                handle = future.result()
            except Exception as exc:
                self.node.get_logger().error(f"Nav2 请求失败 — {exc}")
                return accepted(None)
            if not handle.accepted:
                return accepted(None)
            accepted(handle)
            handle.get_result_async().add_done_callback(lambda done: finished(self.result_error(done)))

        try:
            response = self.client.send_goal_async(request, feedback_callback=on_feedback)
        except Exception as exc:
            self.node.get_logger().error(f"Nav2 请求失败 — {exc}")
            return accepted(None)
        response.add_done_callback(on_response)

    def cancel(self, handle, callback):
        def done(future):
            try:
                confirmed = bool(future.result().goals_canceling)
            except Exception:
                confirmed = False
            callback(confirmed)

        try:
            cancellation = handle.cancel_goal_async()
        except Exception:
            return callback(False)
        cancellation.add_done_callback(done)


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
        adapter.display.close()
        adapter.close()
        maps.close()
        adapter.diagnostics.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    serve()
