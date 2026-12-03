"""Shared SI-unit limits for the fixed-step pilot controller."""

import math

PILOT_RADIUS = 0.30
PILOT_HEIGHT = 1.80
PILOT_TICK_HZ = 120
PILOT_WALK_SPEED = 3
PILOT_RUN_SPEED = 6
PILOT_RESPONSE = 18
PILOT_TURN_RATE = math.radians(120)
PILOT_JUMP_SPEED = 5.2
PILOT_GRAVITY = 9.81
PILOT_FALL_SPEED = 25
STEP_HEIGHT = 0.32
WALKABLE_Y = math.cos(math.radians(46))
