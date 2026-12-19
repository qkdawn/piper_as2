"""Bare AS2 Unitree simulation. See docs/navigation-bench.md for FK coverage."""
import json
from math import cos, pi, sin
import os

from .as2 import LENGTH, WIDTH, PADDING, RADIUS, STOP_RADIUS


def enabled():
    return os.getenv("AS2_SIM_BASE") == "unitree" and os.getenv("AS2_SIM_FOOTPRINT") == "unitree"


def footprint(margin=PADDING):
    # Maxima over all collision links and visual meshes, rounded outward to mm.
    # This simulation has no arm. Do not use for a mounted PiPER or payload.
    front, rear, side = .469 + margin, .476 + margin, .306 + margin
    return [[front, side], [-rear, side], [-rear, -side], [front, -side]]


def stop_polygon():
    return footprint(PADDING + (STOP_RADIUS - RADIUS))


def configure(params):
    for key in ("global_costmap", "local_costmap"):
        layer = params[key][key]["ros__parameters"]
        layer.pop("robot_radius", None)
        # Use the same executable envelope as the independent stop monitor.
        layer.update(footprint=json.dumps(stop_polygon()), footprint_padding=0.)
    mppi = params["controller_server"]["ros__parameters"]["FollowPath"]
    for plugin in ("CostCritic", "TrajectoryValidator"):
        mppi.setdefault(plugin, {})["consider_footprint"] = True
    stop = params["collision_monitor"]["ros__parameters"]["CheckBase"]
    stop.pop("radius", None)
    stop.update(type="polygon", points=json.dumps(stop_polygon()))


def standing_monitor(monitor):
    """Offline geometry comparison only. A standing box excludes moving feet."""
    x, y = LENGTH/2, WIDTH/2
    monitor["CheckBase"]["points"] = json.dumps([[x, y], [-x, y], [-x, -y], [x, -y]])
    # Two semicircles with 16 chords each, joined by the straight sides.
    radius = .70/2
    offset = 1.05/2 - radius
    capsule = []
    for sign in (1, -1):
        for i in range(17):
            angle = (i-8)*pi/16
            capsule.append([round(sign*(offset + radius*cos(angle)), 6),
                            round(sign*radius*sin(angle), 6)])
    monitor["FootprintApproach"]["points"] = json.dumps(capsule)
