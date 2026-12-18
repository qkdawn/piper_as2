"""Real Nav2/FAST-LIO2/MuJoCo experiment for the whole-route task bridge.

Imported by check_patrol.py inside the existing locked loopback environment.
Mission supplies sensors and the plant; WaypointPatrol alone owns task progress.
"""
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import queue
import threading
import os

import rclpy
from geometry_msgs.msg import TwistStamped
from lifecycle_msgs.msg import Transition
from lifecycle_msgs.srv import ChangeState

from as2_localization.mission import ZERO
from as2_localization.experiment import publish_result
from as2_localization.runtime import free_heading_tree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from onboard.navigation import Patrol, RosTransport
from onboard.waypoint_navigation import WaypointPatrol, WaypointTransport


def check(node, children, binary, *, serve=False, pause_ms=250, manual_interruption=False):
    from task_resources import TaskResources
    resources = None
    reports = []
    def report(text):
        reports.append(text)
        if serve: print(text, flush=True)
    single = RosTransport(node)
    single.free_heading = free_heading_tree(node.work, node.navigator.network)
    task = (WaypointPatrol(WaypointTransport(node, single), report, lambda:node.map_id)
            if binary else Patrol(single, report, lambda:node.map_id))
    velocity, received = ZERO, -100

    def command_velocity(msg):
        nonlocal velocity, received
        velocity = (msg.twist.linear.x, msg.twist.linear.y, msg.twist.angular.z)
        received = node.iteration

    node.create_subscription(TwistStamped, '/cmd_vel', command_velocity, 10)

    def until(predicate, timeout, stage):
        deadline = time.monotonic()+timeout
        while not predicate():
            if any(child.poll() is not None for child in children):
                raise RuntimeError('navigation process exited: '+stage)
            if time.monotonic() > deadline:
                raise TimeoutError(stage+': '+str(task.snapshot()))
            # Same command freshness as check_patrol; this is the simulator's
            # plant interface, not another controller or waypoint scheduler.
            drive = velocity if task.phase == 'running' and node.iteration-received < 4 else ZERO
            node.advance(drive)
            end = time.monotonic()+.01
            while time.monotonic() < end:
                rclpy.spin_once(node, timeout_sec=.002)
            node.update()
            if resources: resources.sample()
            if task.phase == 'failed':
                raise RuntimeError(stage+': '+task.error)

    log_path = node.work/'waypoint_follower.log'
    with log_path.open('w') as log:
        process = subprocess.Popen([str(binary), '--ros-args', '-p', 'use_sim_time:=true',
            '-p', 'stop_on_failure:=true', '-p', 'bond_heartbeat_period:=0.0',
            '-p', 'waypoint_task_executor_plugin:=wait_at_waypoint',
            '-p', 'wait_at_waypoint.plugin:=nav2_waypoint_follower::WaitAtWaypoint',
            '-p', 'wait_at_waypoint.waypoint_pause_duration:='+str(pause_ms)], stdout=log, stderr=log) if binary else None
        if process: children = [*children, process]
        try:
            if process:
                service = node.create_client(ChangeState, '/waypoint_follower/change_state')
                until(service.service_is_ready, 15, 'waypoint lifecycle service')
                for transition in (Transition.TRANSITION_CONFIGURE, Transition.TRANSITION_ACTIVATE):
                    request = ChangeState.Request()
                    request.transition.id = transition
                    future = service.call_async(request)
                    until(future.done, 15, 'waypoint lifecycle transition')
                    assert future.result().success
            until(lambda: node.phase == 'ready' and task.transport.ready() and single.pose() is not None,
                  45, 'localization startup')
            if serve:
                inbox = queue.Queue()
                def read_commands():
                    for line in sys.stdin: inbox.put(line.strip())
                    inbox.put(None)
                threading.Thread(target=read_commands, daemon=True).start()
                task.report()
                deadline = time.monotonic()+180
                while time.monotonic() < deadline:
                    while not inbox.empty():
                        text = inbox.get_nowait()
                        if text is None:
                            publish_result(node.work, 'waypoint-browser-result.json', dict(
                                snapshot=task.snapshot(), contacts=node.plant.contacts,
                                truth=node.plant.d.qpos[:3].tolist(), travel_m=node.plant.travel))
                            return
                        task.command(text)
                    # One simulator tick, then service ROS callbacks and report.
                    drive = velocity if task.phase == 'running' and node.iteration-received < 4 else ZERO
                    node.advance(drive)
                    rclpy.spin_once(node, timeout_sec=.005)
                    node.update()
                    if node.iteration % 5 == 0: task.report()
                    if any(child.poll() is not None for child in children):
                        raise RuntimeError('navigation process exited during browser session')
                raise TimeoutError('browser experiment observation deadline')
            points = [[0., .85, None], [0., 1.65, math.pi/2]]
            resources = TaskResources([os.getpid(), *[child.pid for child in children]])
            task.command('as2nav/'+json.dumps(dict(op='start',id='simulation-route',epoch=task.epoch,
                mapId=node.map_id,waypoints=points)))
            interruption = None
            if manual_interruption:
                until(lambda: task.index == 1 and task.phase == 'running', 40, 'first station')
                task.command('as2nav/'+json.dumps(dict(op='pause',id='simulation-pause',epoch=task.epoch)))
                until(lambda: not task.pending, 15, 'cancel terminal result')
                assert task.phase == 'paused' and task.index == 1, task.snapshot()
                for _ in range(5):
                    node.advance(ZERO)
                    rclpy.spin_once(node, timeout_sec=.01)
                before = single.pose()
                stopped_velocity = node.plant.d.qvel.tolist()
                # Explicit offline operator input applied at the existing plant
                # interface, while the navigation action has ended.
                for _ in range(10):
                    node.advance((.08, 0., 0.))
                    rclpy.spin_once(node, timeout_sec=.01)
                for _ in range(5):
                    node.advance(ZERO)
                    rclpy.spin_once(node, timeout_sec=.01)
                after = single.pose()
                assert task.phase == 'paused' and task.index == 1, task.snapshot()
                interruption = dict(completed_at_takeover=task.index, before=before, after=after,
                    displacement_m=math.dist(before[:2], after[:2]),
                    velocity_before_manual=stopped_velocity,
                    velocity_after_manual=node.plant.d.qvel.tolist())
                task.command('as2nav/'+json.dumps(dict(op='resume',id='simulation-resume',epoch=task.epoch)))
            until(lambda: task.phase == 'arrived', 60, 'mixed-heading route')
            # Observe stationary sensor frames after action completion. Report
            # errors as measurements, without adding a runtime acceptance gate.
            for _ in range(5):
                node.advance(ZERO)
                rclpy.spin_once(node, timeout_sec=.01)
            estimate = single.pose()
            truth = node.plant.d.qpos[:3].tolist()
            result = dict(simulation=True, level='Nav2 + FAST-LIO2 + MuJoCo, planar plant',
                executor='waypoint' if binary else 'baseline', resources=resources.result(),
                manual_interruption=interruption,
                waypoint_pause_ms=pause_ms if binary else None,
                completed=task.index, phase=task.phase, waypoints=points, pose=estimate,
                truth=truth, final_position_error_m=math.dist(node.plant.d.qpos[:2], points[-1][:2]),
                estimated_position_error_m=math.dist(estimate[:2], points[-1][:2]),
                estimated_yaw_error_rad=abs(math.remainder(estimate[2]-points[-1][2], math.tau)),
                contacts=node.plant.contacts, travel_m=node.plant.travel)
            name = 'waypoint-result.json' if binary else 'task-baseline-result.json'
            if manual_interruption: name = 'waypoint-manual-result.json' if binary else 'task-baseline-manual-result.json'
            publish_result(node.work, name, result)
            print(json.dumps(result), flush=True)
        finally:
            task.close()
            if process:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
