"""Lyrical actions for an operator-ordered patrol on the current simulated map."""
import math
import os
import time

from action_msgs.srv import CancelGoal
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import ComputePathToPose, ComputePathThroughPoses, ComputeRoute, FollowWaypoints, NavigateToPose
from nav2_msgs.msg import CollisionMonitorState
from nav2_msgs.srv import DynamicEdges, SetRouteGraph
from nav_msgs.msg import Trajectory
from rclpy.action import ActionClient
from rclpy.parameter import Parameter
from rclpy.parameter_client import AsyncParameterClient
from visualization_msgs.msg import Marker, MarkerArray
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool

from .as2 import GOAL_XY, GOAL_YAW
from .experiment import publish_result, revision
from .tunnel import Network, OPEN


def pose(point):
    x, y, heading = point
    p = PoseStamped()
    p.header.frame_id = "map"
    p.pose.position.x, p.pose.position.y = float(x), float(y)
    p.pose.orientation.z, p.pose.orientation.w = math.sin(heading/2), math.cos(heading/2)
    return p


def graph(points):
    # Node 0 is the start. Station numbers remain stable even for a return visit.
    features = [
        dict(type="Feature", properties=dict(id=i, frame="map"),
             geometry=dict(type="Point", coordinates=p[:2]))
        for i, p in enumerate(points)
    ]
    for i, (a, b) in enumerate(zip(points, points[1:])):
        features.append(dict(type="Feature", properties=dict(id=len(points)+i, startid=i, endid=i+1),
                             geometry=dict(type="MultiLineString", coordinates=[[a[:2], b[:2]]])))
    return dict(type="FeatureCollection", features=features)


def wait_for(future):
    # Yield to the sensor, stop and heartbeat loop on every simulation tick.
    while not future.done():
        yield
    return future.result()


def compute(client, request, message):
    handle = yield from wait_for(client.send_goal_async(request))
    if not handle.accepted:
        raise ValueError(message)
    response = yield from wait_for(handle.get_result_async())
    if response.status != 4 or response.result.error_code:
        raise ValueError(message)
    return response.result


class Navigator:
    def __init__(self, node):
        self.node = node
        file = os.getenv("AS2_TUNNEL_NETWORK")
        self.network = Network(file, revision(node.work)) if file else None
        self.dynamic = None
        self.active = False
        if node.lio:
            from nav2_msgs.action import SmoothPath
            from rclpy.action import ActionServer
            self.smoother = ActionServer(node, SmoothPath, "/as2/center_path", self.center)
        self.initial_path = False
        self.monitor_stop = None
        node.create_subscription(CollisionMonitorState, "/collision_monitor_state", self.monitor, 10)
        node.create_subscription(NavigateToPose.Impl.FeedbackMessage, "/navigate_to_pose/_action/feedback",
                                 self.feedback, 10)
        self.visualizer = AsyncParameterClient(node, "controller_server")
        self.visualizing = False
        node.create_subscription(MarkerArray, "/controller_server/candidate_trajectories",
                                 self.candidates, 1)
        self.set_graph = node.create_client(SetRouteGraph, "/route_server/set_route_graph")
        self.route = ActionClient(node, ComputeRoute, "/compute_route")
        self.through = ActionClient(node, ComputePathThroughPoses, "/compute_path_through_poses")
        self.single = ActionClient(node, NavigateToPose, "/navigate_to_pose")
        self.patrol = ActionClient(node, FollowWaypoints, "/follow_waypoints")
        self.cancel_station = node.create_client(CancelGoal, "/navigate_to_pose/_action/cancel_goal")
        self.following = False
        self.cancellation = None
        node.create_subscription(Bool, "/lifecycle_manager/managed_nodes_activated", self.activation,
                                 QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        node.create_subscription(Trajectory, "/controller_server/optimal_trajectory", self.trajectory, 5)

    async def center(self, handle):
        from nav2_msgs.action import SmoothPath
        from .clearance import check_start, refine
        begin = time.monotonic_ns()
        await self.node.path_window()
        result = SmoothPath.Result()
        result.path = handle.request.path
        debug = getattr(self.node, "path_diagnostics", None)
        if debug is not None:
            raw = [[p.pose.position.x, p.pose.position.y] for p in result.path.poses]
        try:
            initial, self.initial_path = self.initial_path, False
            if initial and handle.request.check_for_collisions:
                xy = await check_start(result.path, self.node, debug)
            else:
                xy = refine(result.path, self.node.global_grid, check=handle.request.check_for_collisions)
            if self.network:
                self.network.check(xy)
        except ValueError as exc:
            if debug is not None:
                debug.append(dict(tick=self.node.iteration, original=raw, rejected=str(exc)))
            result.error_code = result.INVALID_PATH
            result.error_msg = str(exc)
            handle.abort()
            return result
        elapsed = time.monotonic_ns()-begin
        limit = handle.request.max_smoothing_duration
        result.smoothing_duration.sec, result.smoothing_duration.nanosec = divmod(elapsed, 10**9)
        if elapsed > limit.sec*10**9 + limit.nanosec:
            result.error_code = result.TIMEOUT
            handle.abort()
            return result
        if debug is not None:
            debug.append(dict(tick=self.node.iteration, original=raw, refined=xy))
        self.node.path_xy = xy
        result.was_completed = True
        handle.succeed()
        return result

    def monitor(self, msg):
        self.monitor_stop = (msg.polygon_name or "STOP") if msg.action_type == msg.STOP else None

    def feedback(self, msg):
        if self.node.phase in ("starting", "running") and self.node.evaluation:
            self.node.evaluation.feedback(bytes(msg.goal_id.uuid), msg.feedback.number_of_recoveries)

    def show_candidates(self, enabled):
        # Optional diagnostics must never gate startup or motion.
        if self.visualizing != enabled and self.visualizer.services_are_ready():
            self.visualizing = enabled
            request = self.visualizer.set_parameters_atomically([
                Parameter("FollowPath.visualize", value=enabled)])
            request.add_done_callback(self.visualization_result)

    def visualization_result(self, future):
        if future.exception() or not future.result().result.successful:
            self.visualizing = False
            self.node.get_logger().warn("MPPI candidate visualization unavailable")

    def candidates(self, msg):
        if self.visualizing and self.node.phase == "running":
            self.node.candidates = [
                [[round(p.x, 3), round(p.y, 3)] for p in marker.points]
                for marker in msg.markers if marker.header.frame_id == "odom"
                and marker.type == Marker.LINE_STRIP and marker.action == Marker.ADD]

    def activation(self, msg):
        self.active = msg.data

    def trajectory(self, msg):
        if self.node.phase == "running" and msg.header.frame_id == "odom":
            self.node.local_xy = [[p.pose.position.x, p.pose.position.y] for p in msg.points]

    def ready(self):
        return (self.active and self.set_graph.service_is_ready()
                and self.cancel_station.service_is_ready()
                and all(c.server_is_ready() for c in (self.route, self.through, self.single, self.patrol)))

    def resolve_headings(self):
        node = self.node
        start = node.position()
        points = node.waypoints or [node.goal]
        for i in range(node.completed, len(points)):
            point = points[i]
            if node.auto_yaw[i]:
                request = ComputePathToPose.Goal(planner_id="FreeHeading", start=pose(start),
                                                 use_start=True, goal=pose(point))
                result = yield from compute(node.planner, request, f"第 {i+1} 站不可达，请调整巡检点")
                xy = [(p.pose.position.x, p.pose.position.y) for p in result.path.poses]
                if not xy or math.dist(xy[-1], point[:2]) > .12:
                    raise ValueError(f"第 {i+1} 站没有完整路径")
                q = result.path.poses[-1].pose.orientation
                point[2] = 2 * math.atan2(q.z, q.w)
                if not node.waypoints:
                    yield result.path, [list(p) for p in xy]
            start = point

    def network_preview(self, target):
        node, net = self.node, self.network
        version = net.version
        start, goal = net.nearest(node.position()), net.nearest(target)
        if start == goal:
            raise ValueError("请选择另一拓扑节点")
        graph_data, opened, closed = net.graph()
        publish_result(node.work, "graph.geojson", graph_data)
        request = SetRouteGraph.Request(graph_filepath=str(node.work / "graph.geojson"))
        loaded = yield from wait_for(self.set_graph.call_async(request))
        if not loaded.success:
            raise ValueError("加载隧道网络失败")
        if not self.dynamic:
            names = [n for n,t in node.get_service_names_and_types() if "nav2_msgs/srv/DynamicEdges" in t]
            if len(names) != 1:
                raise ValueError("未找到唯一的动态道路服务")
            self.dynamic = node.create_client(DynamicEdges, names[0])
        while not self.dynamic.service_is_ready():
            yield
        reply = yield from wait_for(self.dynamic.call_async(
            DynamicEdges.Request(opened_edges=opened, closed_edges=closed)))
        if not reply.success:
            raise ValueError("设置封路失败")
        route = yield from compute(self.route, ComputeRoute.Goal(
            start_id=start, goal_id=goal, use_start=True, use_poses=False), "没有开放的隧道路径")
        ids = [p.nodeid for p in route.route.nodes]
        allowed = {(a,b) for a,b,state in net.edges if state in OPEN}
        if (not ids or ids[0] != start or ids[-1] != goal or version != net.version
                or any(tuple(sorted(pair)) not in allowed for pair in zip(ids, ids[1:]))):
            raise ValueError("拓扑路径已失效")
        publish_result(node.work, "selection.json", dict(nodes=ids, closed=closed, service=self.dynamic.srv_name))
        node.waypoints = [[*net.nodes[i], 0.] for i in ids[1:-1]] + [list(target)]
        node.auto_yaw = [True]*(len(ids)-2) + [node.terminal_auto]
        node.route_ids = list(range(len(ids)))
        node.completed = 0
        node.goal = node.waypoints[0]
        yield from self.preview()

    def preview(self):
        node = self.node
        if not node.route_ids:
            points = [node.position(), *node.waypoints]
            publish_result(node.work, "graph.geojson", graph(points))
            request = SetRouteGraph.Request(graph_filepath=str(node.work / "graph.geojson"))
            loaded = yield from wait_for(self.set_graph.call_async(request))
            if not loaded.success:
                raise ValueError("巡检路线图加载失败")
            route = yield from compute(self.route, ComputeRoute.Goal(
                start_id=0, goal_id=len(node.waypoints), use_start=True, use_poses=False), "无法计算巡检路线")
            ids = [p.nodeid for p in route.route.nodes]
            if ids != list(range(len(points))):
                raise ValueError("巡检路线与站点顺序不符")
            node.route_ids = ids
        yield from self.resolve_headings()
        # Check the entire remaining journey against the costmap before enabling motion.
        request = ComputePathThroughPoses.Goal(planner_id="GridBased")
        request.goals.header.frame_id = "map"
        request.goals.goals = self.stations()[node.completed:]
        result = yield from compute(self.through, request, "巡检路径不通，请调整站点")
        path = result.path
        xy = [[p.pose.position.x, p.pose.position.y] for p in path.poses]
        if (result.last_reached_index != result.ALL_GOALS or path.header.frame_id != "map"
                or not xy or math.dist(xy[-1], node.waypoints[-1][:2]) > .12):
            raise ValueError("巡检路径不完整，请调整站点")
        if self.network:
            self.network.check(xy)
        yield path, xy

    def stations(self):
        return [pose(self.node.waypoints[i-1]) for i in self.node.route_ids[1:]]

    def execute(self):
        node = self.node
        self.initial_path = True
        self.following = bool(node.waypoints)
        self.cancellation = None
        if not self.following:
            return self.single.send_goal_async(NavigateToPose.Goal(pose=pose(node.goal)))
        goal = FollowWaypoints.Goal(poses=self.stations(), goal_index=node.completed)
        return self.patrol.send_goal_async(goal, feedback_callback=self.progress)

    def stop_station(self):
        # Cancel the inner goal first. With stop_on_failure the follower then drains
        # its result before accepting a resume. Canceling the outer action directly
        # can leave a late BT result queued on the follower's private executor.
        if self.cancellation and (not self.cancellation.done() or self.cancellation.result().goals_canceling):
            return
        # During a waypoint wait there is no active BT goal. Retry on the next tick.
        request = CancelGoal.Request()
        request.goal_info.stamp = self.node.stamp
        self.cancellation = self.cancel_station.call_async(request)

    def accepted_station(self, index):
        # Smac's last lattice heading can differ from the operator's continuous
        # angle. Verify the original pose before crediting the station.
        node = self.node
        goal = node.waypoints[index] if node.waypoints else node.goal
        current = node.position()
        automatic = node.auto_yaw and node.auto_yaw[index]
        if (math.dist(current[:2], goal[:2]) > GOAL_XY or
                (not automatic and abs(math.remainder(current[2]-goal[2], math.tau)) > GOAL_YAW)):
            node.stop("blocked", "定位结果未满足指定到站位置或朝向，请重新规划")
            return False
        return True

    def progress(self, event):
        node = self.node
        if (node.phase == "running" and node.follow_handle.goal_id == event.goal_id
                and node.completed < event.feedback.current_waypoint < len(node.waypoints)):
            if not self.accepted_station(event.feedback.current_waypoint-1):
                return
            node.completed = event.feedback.current_waypoint
            node.goal = node.waypoints[node.completed]
