"""Orbit and eye-level observation for the on-foot controller."""

import math

import numpy as np

from engine.camera import ORBIT_PITCH_LIMIT, ORBIT_SENSITIVITY, Camera
from game.camera_policy import CameraObstruction
from game.player_control import EYE_HEIGHT, UP


class PedestrianCamera(Camera):
    """Use the vehicle camera matrices with independent pilot orbit state."""

    def __init__(self, obstruction=CameraObstruction.GEOMETRY):
        super().__init__()
        self.obstruction = CameraObstruction(obstruction)
        self.mode = "PILOT"
        self._heading = 0.0
        self.reset_orbit()

    @property
    def label(self):
        return "ON FOOT · EYES" if self.first_person else "ON FOOT"

    @property
    def first_person(self):
        return self._distance < 0.35

    def reset_orbit(self):
        self.orbit_yaw = 0.0
        self.orbit_pitch = -0.18
        self.orbit_distance = self._distance = 4.5

    def begin(self, pilot):
        self.reset_orbit()
        self._heading = pilot.heading

    def orbit_drag(self, dx, dy):
        self.orbit_yaw -= dx * ORBIT_SENSITIVITY
        self.orbit_pitch = float(
            np.clip(
                self.orbit_pitch - dy * ORBIT_SENSITIVITY, -ORBIT_PITCH_LIMIT, ORBIT_PITCH_LIMIT
            )
        )

    def orbit_zoom(self, scroll):
        self.orbit_distance = float(
            np.clip(
                (self.orbit_distance + 0.3) * math.exp(np.clip(-0.24 * scroll, -20, 20)) - 0.3, 0, 8
            )
        )

    def look_direction(self):
        yaw = self._heading + self.orbit_yaw
        return np.array((math.sin(yaw), 0, math.cos(yaw)))

    def observe(self, pilot, space, dt):
        self._heading = pilot.heading
        horizontal = self.look_direction()
        self.forward = horizontal * math.cos(self.orbit_pitch) + UP * math.sin(self.orbit_pitch)
        self.right = np.cross(horizontal, UP)
        self.up = np.cross(self.right, self.forward)
        eye = pilot.position + UP * EYE_HEIGHT
        desired = self.orbit_distance
        if self.obstruction is CameraObstruction.GEOMETRY:
            desired = space.camera_distance(eye, -self.forward, desired)
        alpha = -math.expm1(-14 * max(dt, 0))
        smoothed = self._distance + (desired - self._distance) * alpha
        # Contract immediately for obstructions, smoothly for deliberate zoom.
        self._distance = min(smoothed, desired) if desired < self.orbit_distance else smoothed
        if desired == 0 and self._distance < 0.005:
            self._distance = 0
        self.position[:] = eye - self.forward * self._distance
