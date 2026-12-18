"""Experimental route execution through Nav2's waypoint action.

Uses the existing bridge lifecycle and snapshot, without owning a station
scheduler. Requires the isolated per-station behavior-tree adapter for mixed
headings. Import explicitly; the deployed Navigation entry stays unchanged.
"""
import math

from .navigation import Navigation, Patrol


class WaypointPatrol(Patrol):
    def dispatch(self, data):
        if data.get('op') == 'start':
            loops = data.get('loops', 1)
            if type(loops) is not int or loops < 1:
                raise ValueError('巡检圈数必须为正整数')
            if isinstance(data.get('waypoints'), list):
                data = dict(data, waypoints=data['waypoints'] * loops)
        return super().dispatch(data)

    def issue(self):
        self.route_action = len(self.waypoints) > 1
        if not self.route_action:
            return super().issue()
        if (self.task_map != self.map_id() or not self.map_id()
                or not self.transport.ready() or self.transport.pose() is None):
            self.phase, self.error = 'failed', '机载定位或导航服务不可用'
            return
        self.phase, self.feedback = 'starting', {}
        self.transport.start_route(self.waypoints, self.index,
            self.accepted, self.finished, self.update_feedback)

    def finished(self, status, code, message):
        if not getattr(self, 'route_action', False):
            return super().finished(status, code, message)
        self.handle = None
        if self.pending or self.phase in ('paused', 'stopped'):
            self.pending = False
        elif status != 4 or code:
            self.phase, self.error = 'failed', message or f'Nav2 状态 {status}，错误 {code}'
        else:
            self.index, self.phase = len(self.waypoints), 'arrived'
        self.report()

    def update_feedback(self, data):
        super().update_feedback(data)
        index = data.get('currentWaypoint')
        if (getattr(self, 'route_action', False) and self.phase in ('starting', 'running', 'paused', 'failed')
                and type(index) is int and 0 <= index < len(self.waypoints)):
            self.index = index


class WaypointTransport:
    def __init__(self, node, single):
        from nav2_msgs.action import FollowWaypoints
        from rclpy.action import ActionClient
        from rclpy.parameter_client import AsyncParameterClient
        self.node, self.single, self.action = node, single, FollowWaypoints
        self.client = ActionClient(node, FollowWaypoints, '/follow_waypoints')
        self.parameters = AsyncParameterClient(node, '/waypoint_follower')

    def __getattr__(self, name):
        return getattr(self.single, name)

    def ready(self):
        return (self.single.ready() and self.client.server_is_ready()
                and self.parameters.services_are_ready())

    def start_route(self, points, index, accepted, finished, feedback):
        from geometry_msgs.msg import PoseStamped
        from rclpy.parameter import Parameter
        request = self.action.Goal()
        request.goal_index = index
        # Finite loops are expanded by the task boundary, so the official
        # current_waypoint is an absolute index even after missed feedback.
        request.number_of_loops = 0
        trees = []
        for x, y, yaw in points:
            point = PoseStamped()
            point.header.frame_id = 'map'
            point.pose.position.x, point.pose.position.y = float(x), float(y)
            trees.append(self.single.free_heading if yaw is None else '')
            if yaw is None:
                yaw = self.single.pose()[2]
            point.pose.orientation.z, point.pose.orientation.w = math.sin(yaw/2), math.cos(yaw/2)
            request.poses.append(point)

        def result(done):
            try:
                response = done.result()
                r = response.result
                missed = [dict(index=w.waypoint_index, code=w.error_code, message=w.error_msg)
                          for w in r.missed_waypoints]
                if missed:
                    feedback(dict(currentWaypoint=min(w['index'] for w in missed), missedWaypoints=missed))
                finished(response.status, r.error_code or (self.action.Result.UNKNOWN if missed else 0), r.error_msg)
            except Exception as exc:
                finished(0, -1, str(exc))

        def response(done):
            try:
                handle = done.result()
            except Exception:
                return accepted(None)
            if not handle.accepted:
                return accepted(None)
            accepted(handle)
            handle.get_result_async().add_done_callback(result)

        def configured(done):
            try:
                configured_result = done.result()
                if not configured_result.results or not all(r.successful for r in configured_result.results):
                    return accepted(None)
                self.client.send_goal_async(request, feedback_callback=lambda msg:
                    feedback(dict(currentWaypoint=msg.feedback.current_waypoint))).add_done_callback(response)
            except Exception:
                accepted(None)

        self.parameters.set_parameters([
            Parameter('as2_behavior_trees', Parameter.Type.STRING_ARRAY, trees)
        ]).add_done_callback(configured)


class WaypointNavigation(Navigation, WaypointPatrol):
    def __init__(self, node, send, map_id):
        super().__init__(node, send, map_id)
        self.transport = WaypointTransport(node, self.transport)
