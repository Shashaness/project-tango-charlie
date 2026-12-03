"""Cheap motion plausibility and prepare-before-commit world transitions."""

import math
from copy import deepcopy
from dataclasses import dataclass

from game.pilot_limits import (
    PILOT_FALL_SPEED,
    PILOT_GRAVITY,
    PILOT_JUMP_SPEED,
    PILOT_RESPONSE,
    PILOT_RUN_SPEED,
    PILOT_TICK_HZ,
    PILOT_TURN_RATE,
    STEP_HEIGHT,
    WALKABLE_Y,
)

from .protocol import ProtocolError

# Receiver-side policy covering about six 20 Hz publications. This is a bounded
# allowance for delivery jitter, not a tolerance added to every displacement.
MAX_CREDIT = 0.30
STEP = 1 / PILOT_TICK_HZ
EPSILON = 1e-8
MAX_HORIZONTAL_ACCEL = 2 * PILOT_RUN_SPEED * PILOT_RESPONSE + PILOT_RUN_SPEED * PILOT_TURN_RATE
SLOPE = math.tan(math.acos(WALKABLE_Y))


class InvalidMotion(ProtocolError):
    def __init__(self, detail):
        super().__init__(detail, "invalid_motion")


@dataclass(frozen=True)
class MotionBudget:
    start: float
    observed: float
    support_limit: float
    credit: float = MAX_CREDIT
    step_credit: float = STEP_HEIGHT


def validate_pilot(previous, proposed, budget, now):
    """Return staged timing state. The caller commits it only with the accepted pose."""
    ticks = proposed["tick"]
    if ticks * STEP > now - budget.start + MAX_CREDIT:
        raise InvalidMotion("Simulation tick leads the coordinator clock")
    credit = min(MAX_CREDIT, budget.credit + max(0, now - budget.observed))
    duration = min(credit, (ticks - previous["tick"]) * STEP)

    x, y, z, w = proposed["orientation"]
    if abs(x) > EPSILON or abs(z) > EPSILON:
        raise InvalidMotion("Pilot orientation must be upright")
    yaw = 2 * math.atan2(y, w)
    old_yaw = 2 * math.atan2(previous["orientation"][1], previous["orientation"][3])
    turn = abs(math.remainder(yaw - old_yaw, math.tau))
    ax, ay, az = proposed["angular_velocity"]
    if abs(ax) > EPSILON or abs(az) > EPSILON or abs(ay) > PILOT_TURN_RATE + EPSILON:
        raise InvalidMotion("Pilot angular velocity exceeds controller limits")
    if turn > PILOT_TURN_RATE * duration + EPSILON:
        raise InvalidMotion("Pilot yaw change exceeds the available simulation interval")

    vx, vy, vz = proposed["linear_velocity"]
    old_x, old_y, old_z = previous["linear_velocity"]
    speed = math.hypot(vx, vz)
    old_speed = math.hypot(old_x, old_z)
    if speed > PILOT_RUN_SPEED + EPSILON or not -PILOT_FALL_SPEED <= vy <= PILOT_JUMP_SPEED:
        raise InvalidMotion("Pilot velocity exceeds controller limits")
    # Blocking may instantly zero a horizontal axis. Charge growth and reversal,
    # while allowing collision-induced deceleration along either axis.
    acceleration = math.hypot(
        vx - min(max(vx, min(0, old_x)), max(0, old_x)),
        vz - min(max(vz, min(0, old_z)), max(0, old_z)),
    )
    speed_limit = old_speed + (PILOT_RUN_SPEED - old_speed) * (
        -math.expm1(-PILOT_RESPONSE * duration)
    )
    if speed > speed_limit + EPSILON or acceleration > MAX_HORIZONTAL_ACCEL * duration + EPSILON:
        raise InvalidMotion("Pilot horizontal acceleration exceeds controller limits")
    if vy < old_y - PILOT_GRAVITY * duration - EPSILON and vy < 0:
        raise InvalidMotion("Pilot downward acceleration exceeds gravity")

    dx, dy, dz = (a - b for a, b in zip(proposed["position"], previous["position"]))
    distance = math.hypot(dx, dz)
    integrated = duration * (old_speed + MAX_HORIZONTAL_ACCEL * (duration + STEP) / 2)
    if distance > min(speed_limit * duration, integrated) + EPSILON:
        raise InvalidMotion("Pilot horizontal displacement exceeds the movement envelope")

    if not duration and (distance or dy):
        raise InvalidMotion("Pilot displacement requires simulation time")

    # The kinematic envelope independently allows a bounded
    # discontinuous step and a grade allowance earned through horizontal travel.
    # A stationary publication cannot replenish the step allowance.
    grade = distance * SLOPE
    support_limit = min(previous["position"][1], budget.support_limit) + grade
    jump_height = PILOT_JUMP_SPEED**2 / (2 * PILOT_GRAVITY)
    if proposed["position"][1] > support_limit + STEP_HEIGHT + jump_height + EPSILON:
        raise InvalidMotion("Pilot rises above the local jump envelope")
    upward = min(PILOT_JUMP_SPEED, max(0, vy + PILOT_GRAVITY * duration))
    upward = upward * duration if vy > 0 or old_y > 0 else 0
    step_used = max(0, dy - upward - grade)
    if (
        step_used > budget.step_credit + EPSILON
        or dy < min(0, old_y - PILOT_GRAVITY * duration) * duration - grade - EPSILON
    ):
        raise InvalidMotion("Pilot vertical displacement exceeds the movement envelope")
    changed = (
        distance > 0
        or dy != 0
        or turn > 0
        or proposed["linear_velocity"] != previous["linear_velocity"]
    )
    return MotionBudget(
        budget.start,
        now,
        support_limit,
        credit - duration if changed else credit,
        max(0, min(STEP_HEIGHT, budget.step_credit - step_used + grade)),
    ), duration


def prepare_states(objects, states, revision, current_revision, validate, validate_batch=None):
    """Stage an exact-membership update against an optimistic world revision."""
    if revision != current_revision:
        raise ProtocolError("World changed before transaction", "stale_transaction")
    if set(states) != {obj.identity for obj in objects}:
        raise ProtocolError("Expected complete transaction membership", "group_state")
    staged = []
    for obj in objects:
        state = deepcopy(states[obj.identity])
        validate(obj, state)
        staged.append((obj, state))
    if validate_batch is not None:
        validate_batch({obj.identity: deepcopy(state) for obj, state in staged})
    return staged
