"""Lyrical actions for an operator-ordered patrol on the current simulated map."""
import json
import math

from action_msgs.srv import CancelGoal
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import ComputePathToPose, ComputePathThroughPoses, ComputeRoute, FollowWaypoints, NavigateToPose
from nav_msgs.msg import Trajectory
from rclpy.action import ActionClient
from rclpy.parameter import Parameter
from rclpy.parameter_client import AsyncParameterClient
from visualization_msgs.msg import Marker, MarkerArray
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import Bool


def pose(point):
    x, y, heading = point
    p = PoseStamped()
    p.header.frame_id = "map"
    p.pose.position.x, p.pose.position.y = float(x), float(y)
    p.pose.orientation.z, p.pose.orientation.w = math.sin(heading/2), math.cos(heading/2)
    return p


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
        node.create_subscription(NavigateToPose.Impl.FeedbackMessage, "/navigate_to_pose/_action/feedback",
                                 self.feedback, 10)
        self.visualizer = AsyncParameterClient(node, "controller_server")
        self.visualizing = False
        node.create_subscription(MarkerArray, "/controller_server/candidate_trajectories",
                                 self.candidates, 1)
        self.network = None
        path = node.work / "active-network.geojson"
        if path.is_file() and json.loads(path.read_bytes()).get("map") == node.map_id:
            self.network = path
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
        return (self.active
                and self.cancel_station.service_is_ready()
                and all(c.server_is_ready() for c in (self.route, self.through, self.single, self.patrol)))

    def resolve_headings(self):
        node = self.node
        start = node.position()
        points = node.waypoints or [node.goal]
        for i in range(node.completed, len(points)):
            point = points[i]
            if node.auto_yaw and node.auto_yaw[i]:
                request = ComputePathToPose.Goal(planner_id="FreeHeading", start=pose(start),
                                                 use_start=True, goal=pose(point))
                result = yield from compute(node.planner, request, f"第 {i+1} 站不可达，请调整巡检点")
                xy = [(p.pose.position.x, p.pose.position.y) for p in result.path.poses]
                if not xy:
                    raise ValueError(f"第 {i+1} 站没有完整路径")
                q = result.path.poses[-1].pose.orientation
                point[2] = 2 * math.atan2(q.z, q.w)
                if not node.waypoints and not self.network:
                    yield result.path, [list(p) for p in xy]
            start = point

    def preview(self):
        node = self.node
        yield from self.resolve_headings()
        stations = self.stations()[node.completed:]
        if self.network:
            start = pose(node.position())
            ids = []
            for target in stations:
                route = yield from compute(self.route, ComputeRoute.Goal(
                    start=start, goal=target, use_start=True, use_poses=True), "路网不连通，请检查引导路线")
                ids.extend(p.nodeid for p in route.route.nodes)
                start = target
            node.route_ids = ids
        # Preview checks the requested stops. Navigation replans through the graph in the BT.
        request = ComputePathThroughPoses.Goal(planner_id="GridBased")
        request.goals.header.frame_id = "map"
        request.goals.goals = stations
        result = yield from compute(self.through, request, "巡检路径不通，请调整站点")
        path = result.path
        xy = [[p.pose.position.x, p.pose.position.y] for p in path.poses]
        if (result.last_reached_index != result.ALL_GOALS or path.header.frame_id != "map"
                or not xy):
            raise ValueError("巡检路径不完整，请调整站点")
        yield path, xy

    def stations(self):
        return [pose(point) for point in (self.node.waypoints or [self.node.goal])]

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
