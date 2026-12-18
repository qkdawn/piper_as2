"""Exercise the installed Nav2 Waypoint Follower with a fake navigation server.

No simulator or robot. Run in a dedicated localhost ROS domain with the same
prefix as Nav2. The official executor is real; NavigateToPose results are fake.
"""
import json
import argparse
import sys
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--follower', type=Path, help='experimental binary; installed executor by default')
    parser.add_argument('--station-trees', action='store_true', help='verify optional per-station BT metadata')
    parser.add_argument('--bridge', action='store_true', help='also exercise the experimental task bridge')
    options = parser.parse_args()
    if os.environ.get('ROS_DOMAIN_ID') != '77':
        raise RuntimeError('requires dedicated ROS_DOMAIN_ID=77')
    if os.environ.get('ROS_AUTOMATIC_DISCOVERY_RANGE') != 'LOCALHOST':
        raise RuntimeError('requires ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST')
    import rclpy
    from action_msgs.msg import GoalStatus
    from lifecycle_msgs.srv import ChangeState
    from lifecycle_msgs.msg import Transition
    from geometry_msgs.msg import PoseStamped
    from nav2_msgs.action import FollowWaypoints, NavigateToPose
    from rclpy.action import ActionClient, ActionServer, CancelResponse
    from rclpy.callback_groups import ReentrantCallbackGroup
    from rclpy.executors import MultiThreadedExecutor

    rclpy.init()
    node = rclpy.create_node('waypoint_contract_probe')
    group = ReentrantCallbackGroup()
    visits = []
    failed_stations = set()
    received_trees = []

    def execute(handle):
        visits.append(handle.request.pose.pose.position.x)
        received_trees.append((handle.request.pose.pose.position.x, handle.request.behavior_tree))
        # Delay gives the parent action time to publish current_waypoint.
        for _ in range(20):
            if handle.is_cancel_requested:
                handle.canceled()
                return NavigateToPose.Result()
            time.sleep(.01)
        result = NavigateToPose.Result()
        if handle.request.pose.pose.position.x in failed_stations:
            result.error_code, result.error_msg = 305, 'injected navigation failure'
            handle.abort()
        else:
            handle.succeed()
        return result

    server = ActionServer(node, NavigateToPose, 'navigate_to_pose', execute,
                          cancel_callback=lambda _: CancelResponse.ACCEPT,
                          callback_group=group)
    client = ActionClient(node, FollowWaypoints, 'follow_waypoints', callback_group=group)
    executor = MultiThreadedExecutor(num_threads=4)
    executor.add_node(node)
    spin = threading.Thread(target=executor.spin, daemon=True)
    spin.start()

    def wait(future, timeout=15):
        deadline = time.monotonic() + timeout
        while not future.done():
            if time.monotonic() >= deadline:
                raise TimeoutError('probe observation deadline')
            time.sleep(.01)
        return future.result()

    def change(transition):
        service = node.create_client(ChangeState, '/waypoint_follower/change_state', callback_group=group)
        try:
            assert service.wait_for_service(timeout_sec=10), 'lifecycle service unavailable'
            request = ChangeState.Request()
            request.transition.id = transition
            assert wait(service.call_async(request)).success, 'lifecycle transition failed'
        finally:
            node.destroy_client(service)

    def goal(start=0, loops=0):
        request = FollowWaypoints.Goal()
        for x in (1., 2.):
            pose = PoseStamped()
            pose.header.frame_id = 'map'
            pose.pose.position.x = x
            pose.pose.orientation.w = 1.
            request.poses.append(pose)
        request.goal_index, request.number_of_loops = start, loops
        return request

    prefix = Path(os.environ['CONDA_PREFIX'])
    binary = options.follower or prefix / 'lib/nav2_waypoint_follower/waypoint_follower'
    with tempfile.TemporaryDirectory(prefix='as2-waypoint-contract-') as directory:
        log_path = Path(directory) / 'follower.log'
        with log_path.open('w+') as log:
            arguments = [str(binary), '--ros-args',
                '-p', 'stop_on_failure:=true',
                '-p', 'waypoint_task_executor_plugin:=wait_at_waypoint',
                '-p', 'wait_at_waypoint.plugin:=nav2_waypoint_follower::WaitAtWaypoint',
                '-p', 'wait_at_waypoint.waypoint_pause_duration:=50']
            if options.station_trees:
                arguments += ['-p', 'as2_behavior_trees:=[fixed.xml, free.xml]']
            process = subprocess.Popen(arguments, stdout=log, stderr=log)
            try:
                change(Transition.TRANSITION_CONFIGURE)
                change(Transition.TRANSITION_ACTIVATE)
                assert client.wait_for_server(timeout_sec=10)
                indices = []
                handle = wait(client.send_goal_async(goal(loops=1),
                    feedback_callback=lambda msg: indices.append(msg.feedback.current_waypoint)))
                assert handle.accepted
                result = wait(handle.get_result_async())
                assert result.status == GoalStatus.STATUS_SUCCEEDED, result
                assert result.result.error_code == 0 and not result.result.missed_waypoints
                assert visits == [1., 2., 1., 2.], visits
                assert set(indices) == {0, 1}, indices
                loop_visits = list(visits)

                # Cancel on the second waypoint, wait for terminal result, then
                # submit a fresh goal_index=1 request through the official API.
                visits.clear()
                handle = wait(client.send_goal_async(goal()))
                assert handle.accepted
                deadline = time.monotonic() + 10
                while len(visits) < 2:
                    if time.monotonic() > deadline:
                        raise TimeoutError('second waypoint not observed')
                    time.sleep(.01)
                assert wait(handle.cancel_goal_async()).goals_canceling
                cancelled = wait(handle.get_result_async())
                assert cancelled.status == GoalStatus.STATUS_CANCELED, cancelled
                visits.clear()
                resumed = wait(client.send_goal_async(goal(start=1)))
                assert resumed.accepted
                result = wait(resumed.get_result_async())
                assert result.status == GoalStatus.STATUS_SUCCEEDED, result
                assert result.result.error_code == 0 and not result.result.missed_waypoints
                assert visits == [2.], visits
                resumed_visits = list(visits)
                visits.clear()
                failed_stations.add(2.)
                failed = wait(client.send_goal_async(goal(loops=1)))
                assert failed.accepted
                failure = wait(failed.get_result_async())
                assert failure.status == GoalStatus.STATUS_ABORTED, failure
                assert failure.result.error_code == FollowWaypoints.Result.STOP_ON_MISSED_WAYPOINT
                assert visits == [1., 2.], visits
                missed = failure.result.missed_waypoints
                assert len(missed) == 1 and missed[0].waypoint_index == 1, missed
                assert missed[0].error_code == 305, missed
                expected = {1.: 'fixed.xml', 2.: 'free.xml'} if options.station_trees else {1.: '', 2.: ''}
                assert all(tree == expected[x] for x, tree in received_trees), received_trees
                bridge_result = None
                if options.bridge:
                    if not options.station_trees:
                        raise ValueError('--bridge requires --station-trees and the experimental follower')
                    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
                    from onboard.waypoint_navigation import WaypointPatrol, WaypointTransport

                    class Single:
                        free_heading = 'free.xml'
                        def pose(self): return [0., 0., .4]
                        def ready(self): return True
                        def cancel(self, goal_handle, callback):
                            goal_handle.cancel_goal_async().add_done_callback(
                                lambda done: callback(bool(done.result().goals_canceling)))

                    reports = []
                    task = WaypointPatrol(WaypointTransport(node, Single()), reports.append, lambda:'probe-map')

                    def command(op, **kwargs):
                        task.command('as2nav/'+json.dumps(dict(op=op, epoch=task.epoch,
                            id=str(len(reports)), **kwargs)))

                    def until(predicate):
                        deadline = time.monotonic()+15
                        while not predicate():
                            if time.monotonic() > deadline:
                                raise TimeoutError(str(task.snapshot()))
                            time.sleep(.01)

                    failed_stations.clear()
                    visits.clear()
                    command('start', mapId='probe-map', loops=2, waypoints=[[1.,0.,0.],[2.,0.,None]])
                    until(lambda: task.index == 2)
                    command('pause')
                    until(lambda: not task.pending)
                    assert task.phase == 'paused', task.snapshot()
                    paused_index = task.index
                    assert paused_index == 2, task.snapshot()
                    visits.clear()
                    command('resume')
                    until(lambda: task.phase in ('arrived', 'failed'))
                    assert task.phase == 'arrived' and task.index == 4, task.snapshot()
                    assert visits == [1., 2.], visits
                    assert json.loads(reports[-1][7:])['completed'] == 4
                    bridge_result = dict(paused_index=paused_index, completed=task.index,
                                         resumed_visits=list(visits), phase=task.phase)
                    failed_stations.add(2.)
                    command('start', mapId='probe-map', waypoints=[[1.,0.,0.],[2.,0.,None]])
                    until(lambda: task.phase == 'failed')
                    assert task.index == 1 and task.feedback['missedWaypoints'][0]['code'] == 305
                    failed_stations.clear()
                    visits.clear()
                    command('resume')
                    until(lambda: task.phase in ('arrived', 'failed'))
                    assert task.phase == 'arrived' and task.index == 2, task.snapshot()
                    assert visits == [2.], visits
                    bridge_result['failed_station_retry'] = list(visits)
                if options.station_trees:
                    from rclpy.parameter import Parameter
                    from rclpy.parameter_client import AsyncParameterClient
                    parameters = AsyncParameterClient(node, '/waypoint_follower', callback_group=group)
                    assert parameters.wait_for_services(timeout_sec=10)
                    changed = wait(parameters.set_parameters([
                        Parameter('as2_behavior_trees', value=['fixed.xml'])]))
                    assert all(item.successful for item in changed.results), changed
                    visits.clear()
                    malformed = wait(client.send_goal_async(goal()))
                    assert malformed.accepted
                    rejected = wait(malformed.get_result_async())
                    assert rejected.status == GoalStatus.STATUS_ABORTED, rejected
                    assert rejected.result.error_code == FollowWaypoints.Result.UNKNOWN
                    assert not visits, visits
                print(json.dumps(dict(level='real executor, fake navigation actions, no motion',
                    executor='experimental metadata adapter' if options.follower else 'installed official',
                    bridge=bridge_result,
                    behavior_trees=received_trees,
                    loop_visits=loop_visits, feedback_indices=sorted(set(indices)),
                    cancelled_status=cancelled.status, resumed_visits=resumed_visits,
                    failure_status=failure.status, failure_code=failure.result.error_code,
                    missed_index=missed[0].waypoint_index, child_error=missed[0].error_code)))
            except BaseException:
                log.flush()
                print(log_path.read_text())
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                executor.shutdown(timeout_sec=5)
                spin.join(timeout=5)
                client.destroy()
                server.destroy()
                node.destroy_node()
                rclpy.shutdown()


if __name__ == '__main__':
    main()
