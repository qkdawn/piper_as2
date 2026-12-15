"""Arrival headings and when to allow lateral motion on a simulated inspection."""
from math import atan2, cos, dist, sin

from .as2 import BODY_RADIUS, RADIUS, STOP_RADIUS


def arrival_yaw(path, fallback):
    """Use the last body radius of travel, skipping in-place turns and duplicate poses."""
    end = path[-1]
    for p in reversed(path[:-1]):
        if dist(end, p) >= BODY_RADIUS:
            break
    else:
        p = path[0]
    if dist(end, p) < .05:
        return fallback
    return atan2(end[1]-p[1], end[0]-p[0])


def allow_lateral(pose, goal, scan, angles, enabled):
    """Open the Omni axis near a stop or an obstacle in the forward swept corridor."""
    extra = .12 if enabled else 0.
    if dist(pose[:2], goal[:2]) < BODY_RADIUS + extra:
        return True
    for r, a in zip(scan, angles):
        if r < STOP_RADIUS + .35 + extra and cos(a) > 0 and abs(r*sin(a)) < RADIUS + extra:
            return True
    return False
