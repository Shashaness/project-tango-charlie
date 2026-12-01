"""Pilot-only graphical adapter. Existing local simulation stays on the client."""

import math
from dataclasses import replace

from engine.game import Game
from engine.quaternion import matrix
from game.world_manifest import default_definition


class NetworkGame(Game):
    control_help = (
        "Network pilot: W/S walk, A/D turn, Shift run, Space jump, "
        "drag orbit, scroll zoom, Esc disconnect."
    )

    def __init__(self, connection):
        definition = default_definition()
        (pilot_id,) = (e.identity for e in definition.entities if e.asset.kind == "character")
        super().__init__(
            title=f"PTC Network {connection.session[:8]} (WASD)",
            width=960,
            height=600,
            enemy_count=0,
            world_manifest=replace(definition, player_mode="ON_FOOT", controlled_entity=pilot_id),
        )
        self.connection = connection
        row = connection.snapshot()[connection.avatar]["state"]
        pilot = self.player_control.pilot
        pilot.position[:] = row["position"]
        pilot.position[1] = self.world.ground.height(pilot.position)
        pilot.forward[:] = matrix(row["orientation"])[:3, 2]
        self.pedestrian_camera.begin(pilot)
        self.sequence = 0

    def update(self, dt):
        if self.connection.failure is not None:
            raise ConnectionError(self.connection.failure)
        dt = min(dt, 0.1)
        control = self.player_control
        pilot = control.pilot
        camera = self.pedestrian_camera
        self.camera_input.apply(camera)
        heading = pilot.heading
        pilot.update(
            dt,
            control.space,
            self.input.pilot_advance,
            self.input.pilot_run,
            self.input.pilot_jump,
            steer=self.input.pilot_strafe,
        )
        camera.observe(pilot, control.space, dt)
        self.renderer.camera = camera
        yaw = pilot.heading
        self.sequence += 1
        self.connection.publish(
            {
                "sequence": self.sequence,
                "tick": round(pilot.elapsed * 120),
                "position": pilot.position.tolist(),
                "orientation": [0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
                "linear_velocity": pilot.velocity.tolist(),
                "angular_velocity": [
                    0,
                    math.remainder(yaw - heading, math.tau) / dt if dt else 0,
                    0,
                ],
                "clip": pilot.clip,
            }
        )
        views = []
        for identity, row in self.connection.snapshot().items():
            if identity != self.connection.avatar:
                state = row["state"]
                transform = matrix(state["orientation"])
                transform[:3, 3] = state["position"]
                views.append((transform, state["clip"], state["tick"] / 120))
        self.renderer.remote_pilots = views
