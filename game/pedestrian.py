"""Headless fixed-step pedestrian kinematics shared by local and authoritative controllers."""

import math
from dataclasses import dataclass

from game.pilot_limits import (
    PILOT_FALL_SPEED,
    PILOT_GRAVITY,
    PILOT_JUMP_SPEED,
    PILOT_RESPONSE,
    PILOT_RUN_SPEED,
    PILOT_TICK_HZ,
    PILOT_TURN_RATE,
    PILOT_WALK_SPEED,
    STEP_HEIGHT,
    WALKABLE_Y,
)

STEP = 1 / PILOT_TICK_HZ
VERSION = 1
MAX_INPUT_STEPS = 60
ZERO = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Intent:
    advance: float = 0
    steer: float = 0
    strafe: float = 0
    run: bool = False
    jump: bool = False
    waypoint: tuple | None = None

    def __post_init__(self):
        if any(not math.isfinite(v) or abs(v) > 1 for v in (self.advance, self.steer, self.strafe)):
            raise ValueError("Pedestrian axes must be in [-1, 1]")
        if self.waypoint is not None and (
            len(self.waypoint) != 2 or not all(math.isfinite(v) for v in self.waypoint)
        ):
            raise ValueError("Invalid pedestrian waypoint")


@dataclass(frozen=True)
class State:
    position: tuple
    heading: float
    velocity: tuple = ZERO
    grounded: bool = True


@dataclass(frozen=True)
class Policy:
    walk_speed: float = PILOT_WALK_SPEED
    allow_run: bool = True
    allow_jump: bool = True


EXTERIOR = Policy()
INDOOR = Policy(allow_run=False, allow_jump=False)


class LevelSpace:
    """Horizontal support. An optional planar sweep supplies authoritative obstruction."""

    def __init__(self, height, clear=None):
        self.height = height
        self.clear = clear

    def support(self, point, ceiling):
        return self.height

    def terrain(self, point):
        return self.height

    def normal(self, point):
        return (0, 1, 0)

    def blocked(self, point):
        return self.clear is not None and not self.clear(point[::2], point[::2])

    def traversable(self, start, end):
        return self.clear is None or self.clear(start[::2], end[::2])


def step(state, intent, space, policy=EXTERIOR):
    """Advance exactly one 120 Hz physics sample. Space owns all collision queries."""
    position = list(state.position)
    vx, vy, vz = state.velocity
    heading = state.heading
    sine, cosine = math.sin(heading), math.cos(heading)
    forward_speed = vx * sine + vz * cosine
    lateral_speed = vz * sine - vx * cosine if intent.strafe else 0.0
    distance = None
    if intent.waypoint is not None:
        dx, dz = intent.waypoint[0] - position[0], intent.waypoint[1] - position[2]
        distance = math.hypot(dx, dz)
        if distance:
            heading = math.atan2(dx, dz)
    else:
        heading = math.remainder(heading - intent.steer * PILOT_TURN_RATE * STEP, math.tau)
    sine, cosine = math.sin(heading), math.cos(heading)
    speed = PILOT_RUN_SPEED if policy.allow_run and intent.run else policy.walk_speed
    response = -math.expm1(-PILOT_RESPONSE * STEP)
    length = max(1.0, math.hypot(intent.advance, intent.strafe))
    forward_speed += (intent.advance * speed / length - forward_speed) * response
    lateral_speed += (intent.strafe * speed / length - lateral_speed) * response
    if distance is not None:
        forward_speed = max(0.0, min(forward_speed, distance / STEP))
        lateral_speed = 0.0
    velocity = [
        forward_speed * sine - lateral_speed * cosine,
        vy,
        forward_speed * cosine + lateral_speed * sine,
    ]
    grounded = state.grounded
    if intent.jump and grounded and policy.allow_jump:
        velocity[1], grounded = PILOT_JUMP_SPEED, False

    # Waypoints are route-validated segments; use a direct two-axis sweep to preserve
    # clearance around corners. Human input keeps independent axes for wall sliding.
    axes = ((0, 2),) if distance is not None else ((0,), (2,))
    for group in axes:
        trial = position.copy()
        for axis in group:
            trial[axis] += velocity[axis] * STEP
        if distance is not None and math.isclose(forward_speed * STEP, distance, abs_tol=1e-12):
            trial[0], trial[2] = intent.waypoint
        floor = space.support(trial, position[1] + STEP_HEIGHT if grounded else trial[1])
        if floor > trial[1]:
            if (
                not grounded
                or floor - trial[1] > STEP_HEIGHT
                or (floor == space.terrain(trial) and space.normal(trial)[1] < WALKABLE_Y)
            ):
                for axis in group:
                    velocity[axis] = 0.0
                continue
            trial[1] = floor
        if space.traversable(position, trial):
            position = trial
        else:
            for axis in group:
                velocity[axis] = 0.0

    trial = position.copy()
    velocity[1] = max(velocity[1] - PILOT_GRAVITY * STEP, -PILOT_FALL_SPEED)
    trial[1] += velocity[1] * STEP
    floor = space.support(trial, position[1] + 1e-5)
    grounded = velocity[1] <= 0 and trial[1] <= floor
    if grounded:
        trial[1], velocity[1] = floor, 0.0
    if not space.blocked(trial):
        position = trial
    else:
        velocity[1] = 0.0
    return State(tuple(position), heading, tuple(velocity), grounded)


def animation(before, after, intent):
    speed = math.dist(before.position[::2], after.position[::2]) / STEP
    return "Run" if speed > 3.5 else "Walk" if speed > 0.15 else "Turn" if intent.steer else "Idle"
