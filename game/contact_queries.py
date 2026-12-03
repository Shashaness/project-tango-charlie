"""Scalar geometry shared by the pedestrian controller and headless queries."""

import math


def segment_box_distance_squared(start, end, lower, upper):
    """Minimum squared distance from a segment to an axis-aligned box."""
    delta = [b - a for a, b in zip(start, end)]
    breaks = [0.0, 1.0]
    for a, d, lo, hi in zip(start, delta, lower, upper):
        if abs(d) > 1e-12:
            breaks.extend(t for face in (lo, hi) if 0 < (t := (face - a) / d) < 1)
    breaks.sort()
    nearest = math.inf
    for left, right in zip(breaks, breaks[1:]):
        midpoint = (left + right) / 2
        constrained = []
        for a, d, lo, hi in zip(start, delta, lower, upper):
            value = a + midpoint * d
            if value < lo or value > hi:
                constrained.append((a - min(max(value, lo), hi), d))
        if not constrained:
            return 0.0
        speed = sum(d * d for _, d in constrained)
        t = min(right, max(left, -sum(a * d for a, d in constrained) / speed)) if speed else left
        nearest = min(nearest, sum((a + d * t) ** 2 for a, d in constrained))
    return nearest
