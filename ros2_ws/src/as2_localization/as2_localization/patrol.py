"""Lyrical actions for an operator-ordered patrol on the current simulated map."""
import math

from action_msgs.srv import CancelGoal
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import ComputePathToPose, ComputePathThroughPoses, ComputeRoute, FollowWaypoints, NavigateToPose
from nav2_msgs.srv import SetRouteGraph
from nav_msgs.msg import Trajectory
from rclpy.action import ActionClient
from rclpy.parameter import Parameter
from rclpy.parameter_client import AsyncParameterClient
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool

from .experiment import publish_result
from .approach import allow_lateral, arrival_yaw
from .as2 import SIDESTEP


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
        self.active = False
        self.set_graph = node.create_client(SetRouteGraph, "/route_server/set_route_graph")
        self.route = ActionClient(node, ComputeRoute, "/compute_route")
        self.through = ActionClient(node, ComputePathThroughPoses, "/compute_path_through_poses")
        self.single = ActionClient(node, NavigateToPose, "/navigate_to_pose")
        self.patrol = ActionClient(node, FollowWaypoints, "/follow_waypoints")
        self.cancel_station = node.create_client(CancelGoal, "/navigate_to_pose/_action/cancel_goal")
        self.following = False
        self.cancellation = None
        self.parameters = AsyncParameterClient(node, "controller_server")
        self.lateral = False
        self.adjustment = None
        node.create_subscription(Bool, "/lifecycle_manager/managed_nodes_activated", self.activation,
                                 QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        node.create_subscription(Trajectory, "/controller_server/optimal_trajectory", self.trajectory, 5)

    def activation(self, msg):
        self.active = msg.data

    def trajectory(self, msg):
        if self.node.phase == "running" and msg.header.frame_id == "odom":
            self.node.local_xy = [[p.pose.position.x, p.pose.position.y] for p in msg.points]

    def ready(self):
        return (self.active and self.parameters.services_are_ready() and self.set_graph.service_is_ready()
                and self.cancel_station.service_is_ready()
                and all(c.server_is_ready() for c in (self.route, self.through, self.single, self.patrol)))

    def update_lateral(self):
        # Change the MPPI rollouts, never edit the Collision Monitor's final command.
        node = self.node
        if self.adjustment is not None:
            future, requested, sent = self.adjustment
            if not future.done():
                if node.iteration - sent > 10:
                    node.stop("blocked", "横移设置响应超时，请检查控制器")
                return
            self.adjustment = None
            if future.exception() or not future.result().result.successful:
                node.stop("blocked", "横移设置未生效，已停止导航")
                return
            self.lateral = requested
        enable = allow_lateral(node.position(), node.goal, node.rays, node.plant.angles, self.lateral)
        if enable != self.lateral:
            limit = Parameter("FollowPath.vy_max", value=SIDESTEP if enable else 0.)
            self.adjustment = self.parameters.set_parameters_atomically([limit]), enable, node.iteration

    def resolve_headings(self):
        node = self.node
        start = node.position()
        for i in range(node.completed, len(node.waypoints)):
            point = node.waypoints[i]
            if node.auto_yaw[i]:
                # A chord can cut through walls. Ask Smac for this leg in isolation
                # so return visits and crossing paths cannot select an earlier leg.
                point[2] = math.atan2(point[1]-start[1], point[0]-start[0])
                request = ComputePathToPose.Goal(planner_id="GridBased", start=pose(start),
                                                 use_start=True, goal=pose(point))
                result = yield from compute(node.planner, request, f"第 {i+1} 站不可达，请调整巡检点")
                xy = [(p.pose.position.x, p.pose.position.y) for p in result.path.poses]
                if not xy or math.dist(xy[-1], point[:2]) > .12:
                    raise ValueError(f"第 {i+1} 站没有完整路径")
                point[2] = arrival_yaw(xy, start[2])
            start = point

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
        yield path, xy

    def stations(self):
        return [pose(self.node.waypoints[i-1]) for i in self.node.route_ids[1:]]

    def execute(self):
        node = self.node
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

    def progress(self, event):
        node = self.node
        if (node.phase == "running" and node.follow_handle.goal_id == event.goal_id
                and node.completed < event.feedback.current_waypoint < len(node.waypoints)):
            node.completed = event.feedback.current_waypoint
            node.goal = node.waypoints[node.completed]
