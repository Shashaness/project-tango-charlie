"""Pose-aware box contacts and fixed-step movement recovery."""

from dataclasses import dataclass
from itertools import combinations, product
from math import ceil

import numpy as np

EPSILON = 1e-6
CORNERS = np.asarray(tuple(product((-1, 1), repeat=3)))
EDGES = tuple(
    (a, b) for a, b in combinations(range(8), 2) if np.count_nonzero(CORNERS[a] != CORNERS[b]) == 1
)


@dataclass(frozen=True)
class Box:
    center: np.ndarray
    half: np.ndarray
    axes: np.ndarray

    @classmethod
    def from_bounds(cls, lower, upper, transform=None):
        center, half = (lower + upper) / 2, (upper - lower) / 2
        if transform is None:
            return cls(center, half, np.eye(3))
        linear = transform[:3, :3]
        scale = np.linalg.norm(linear, axis=0)
        return cls(transform[:3, 3] + linear @ center, half * scale, linear / scale)

    def points(self):
        return self.center + (CORNERS * self.half) @ self.axes.T

    def bounds(self):
        extent = abs(self.axes) @ self.half
        return self.center - extent, self.center + extent

    def penetration(self, other):
        """Minimum separating translation over the 15 oriented-box SAT axes."""
        delta = other.center - self.center
        if np.any(abs(delta) >= abs(self.axes) @ self.half + abs(other.axes) @ other.half):
            return 0.0
        cross = np.cross(self.axes.T[:, None], other.axes.T[None, :]).reshape(9, 3)
        axes = np.concatenate((self.axes.T, other.axes.T, cross))
        lengths = np.linalg.norm(axes, axis=1)
        axes = axes[lengths > EPSILON] / lengths[lengths > EPSILON, None]
        depths = abs(axes @ self.axes) @ self.half + abs(axes @ other.axes) @ other.half
        depths -= abs(axes @ delta)
        if depths.min() <= EPSILON:
            return 0.0
        # Ground vehicles resolve overlap by traveling across the ground plane.
        # A shallow vertical contact should not mask decreasing horizontal overlap.
        horizontal = np.linalg.norm(axes[:, [0, 2]], axis=1)
        return float(np.min(depths[horizontal > EPSILON] / horizontal[horizontal > EPSILON]))


def sample_count(old, new):
    travel = max(
        np.linalg.norm(a.points() - b.points(), axis=1).max() for a, b in zip(old, new, strict=True)
    )
    return max(2, ceil(travel / 0.10))


def blocked(old, samples):
    """Accept escape only when depth never increases and decreases by the end."""
    if max(samples) <= EPSILON:
        return False
    if old <= EPSILON or samples[-1] >= old - EPSILON:
        return True
    return any(after > before + EPSILON for before, after in zip((old, *samples), samples))


def obstacle_contact(space, poses, exclude):
    """Return the first blocking obstacle and its starting and peak penetration."""
    bounds = np.asarray([box.bounds() for row in poses for box in row])
    lo, hi = bounds[:, 0].min(axis=0), bounds[:, 1].max(axis=0)
    for identity, lower, upper in space.named_boxes(lo, hi, exclude, include_towables=False):
        if np.any(lower >= hi) or np.any(upper <= lo):
            continue
        obstacle = Box.from_bounds(lower, upper)
        # Test each proxy individually so a new contact cannot hide behind an old one.
        for boxes in zip(*poses, strict=True):
            old, *samples = [box.penetration(obstacle) for box in boxes]
            if blocked(old, samples):
                return identity, old, max(samples), obstacle
    return None


def mutual_contact(first, second, permitted_pair=None):
    for i, left in enumerate(zip(*first, strict=True)):
        for j, right in enumerate(zip(*second, strict=True)):
            if (i, j) == permitted_pair:
                continue
            old, *samples = [a.penetration(b) for a, b in zip(left, right, strict=True)]
            if blocked(old, samples):
                return old, max(samples), right[-1]
    return None


def pose_samples(old, new, make_boxes, count):
    from math import remainder, tau

    position, *angles = old
    end, *target = new
    delta = np.array([remainder(b - a, tau) for a, b in zip(angles, target, strict=True)])
    return [
        make_boxes(position + (end - position) * t, *(angles + delta * t))
        for t in np.linspace(0, 1, count + 1)
    ]
