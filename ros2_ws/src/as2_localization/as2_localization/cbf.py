"""Velocity-level CBF-QP for static scan returns in the isolated Unitree simulator."""
import math
import time

import numpy as np


RADIUS = .350
HALF_SEGMENT = .175
TIP = HALF_SEGMENT + RADIUS
HORIZON = 1.2


def _project(target, rows, limits):
    """Euclidean projection onto A u <= b. Zero is feasible, at most 3 active rows."""
    u = np.zeros(3)
    active = []
    for _ in range(32):
        step = target - u
        if active:
            basis = rows[active]
            multipliers, _, rank, _ = np.linalg.lstsq(basis.T, step, rcond=None)
            if rank < len(active):
                break
            step -= basis.T @ multipliers
        if np.linalg.norm(step) < 1e-10:
            if not active or min(multipliers) >= -1e-10:
                if np.all(rows @ u <= limits + 1e-9):
                    return u
                break
            active.pop(int(np.argmin(multipliers)))
            continue
        rates = rows @ step
        ratios = np.full(len(rows), np.inf)
        np.divide(limits - rows @ u, rates, out=ratios, where=rates > 1e-10)
        i = int(ratios.argmin())
        if ratios[i] >= 1:
            u += step
        else:
            u += max(0., ratios[i]) * step
            active.append(i)
    raise ArithmeticError("CBF-QP did not converge")


def filter_velocity(command, points):
    """Project (vx, vy, yaw rate) without adding, reversing or increasing any axis."""
    target = np.array(command, dtype=float)
    if target.shape != (3,) or not np.isfinite(target).all():
        raise ValueError("invalid command")
    xy = np.asarray(points, dtype=float)
    if xy.ndim != 2 or xy.shape[1] != 2 or not np.isfinite(xy).all():
        raise ValueError("invalid scan")
    # Scale yaw into m/s at the capsule tip for the least-change objective.
    target[2] *= TIP
    x, y = xy.T
    center = np.clip(x, -HALF_SEGMENT, HALF_SEGMENT)
    d = np.hypot(x-center, y)
    if np.any(d < 1e-9):
        raise ValueError("undefined contact normal")
    nx, ny = (x-center)/d, y/d
    # h = d - radius. For static obstacles, -h_dot = n.v + center_x*n_y*yaw.
    # Inside the buffer forbid further closing, without forcing an escape motion.
    rows = np.column_stack((nx, ny, center*ny/TIP))
    limits = np.maximum(d - RADIUS, 0.) / HORIZON
    if np.all(rows @ target <= limits):
        return tuple(command)
    upper, lower = np.maximum(target, 0.), np.minimum(target, 0.)
    rows = np.vstack((rows, np.eye(3), -np.eye(3)))
    limits = np.concatenate((limits, upper, -lower))
    result = np.clip(_project(target, rows, limits), lower, upper)
    result[np.abs(result) < 1e-10] = 0.
    result[2] /= TIP
    return tuple(map(float, result))


def scan_points(scan):
    # Trial publishes virtual_scan with an identity transform to base_footprint.
    if scan.header.frame_id != "virtual_scan" or not (0 < scan.range_min < scan.range_max
            and scan.angle_increment > 0 and math.isfinite(scan.angle_min)
            and math.isfinite(scan.angle_increment) and math.isfinite(scan.range_max)):
        raise ValueError("invalid scan geometry")
    ranges = np.asarray(scan.ranges, dtype=float)
    if not len(ranges) or np.any(np.isnan(ranges) | (ranges < scan.range_min)):
        raise ValueError("invalid ranges")
    valid = ranges <= scan.range_max
    angle = scan.angle_min + np.flatnonzero(valid)*scan.angle_increment
    return ranges[valid, None] * np.column_stack((np.cos(angle), np.sin(angle)))


def attach(node):
    """Only the simulation mission subscribes. CheckBase still owns cmd_vel."""
    from geometry_msgs.msg import TwistStamped
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import LaserScan

    pub = node.create_publisher(TwistStamped, "cmd_vel_cbf", 1)
    latest = None

    def receive(scan):
        nonlocal latest
        latest = scan, time.monotonic()

    def update(msg):
        out = TwistStamped()
        out.header = msg.header
        v = msg.twist
        requested = (v.linear.x, v.linear.y, v.angular.z)
        try:
            if latest is None or getattr(node, "stamp", None) is None:
                raise ValueError("missing scan")
            scan, received = latest
            now = Time.from_msg(node.stamp)
            ages = [(now - Time.from_msg(stamp)).nanoseconds / 1e9
                    for stamp in (scan.header.stamp, msg.header.stamp)]
            if min(ages) < 0 or max(ages) > 1. or time.monotonic() - received > 1.:
                raise ValueError("stale scan or command")
            result = filter_velocity(requested, scan_points(scan))
            out.twist.linear.x, out.twist.linear.y, out.twist.angular.z = result
            node.approach_source = "CBF-QP" if result != requested else ""
        except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
            node.approach_source = "CBF-QP: " + str(exc)
        pub.publish(out)

    node.create_subscription(LaserScan, "scan", receive, qos_profile_sensor_data)
    node.create_subscription(TwistStamped, "cmd_vel_smoothed", update, 1)
