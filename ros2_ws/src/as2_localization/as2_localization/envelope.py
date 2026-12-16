"""Candidate planar footprint from sampled visualization poses, not a certified gait."""
from math import isfinite

from .as2 import LENGTH, WIDTH


def sampled_footprint(margin=0.):
    """Union of the nominal body and the measured sweep, rounded outward to mm.

    Regenerate the measured extrema with script/experiments/walk-footprint.py.
    Coordinates are metres in base_footprint, counterclockwise from front left.
    """
    if not isfinite(margin) or margin < 0:
        raise ValueError("Invalid footprint padding")
    front = max(LENGTH/2, .338) + margin
    rear = max(LENGTH/2, .436) + margin
    half = max(WIDTH/2, .276) + margin
    return [[front, half], [-rear, half], [-rear, -half], [front, -half]]
