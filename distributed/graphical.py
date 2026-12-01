"""Pilot-only graphical adapter. Existing local simulation stays on the client."""

import math
from dataclasses import replace

from engine.game import Game
from engine.quaternion import matrix
from game.world_manifest import load_manifest

from .arrival_view import recovery_view, verify_local_projection
from .catalog import ARRIVAL, Lifetime
from .interpolation import MotionHistory


class NetworkGame(Game):
    control_help = (
        "Network pilot: W/S walk, A/D turn, Shift run, Space jump, "
        "drag orbit, scroll zoom, Esc disconnect."
    )

    def __init__(self, connection, interpolation_ms=100):
        definition = load_manifest(ARRIVAL / "world.json")
        (pilot_id,) = (e.identity for e in definition.entities if e.asset.kind == "character")
        super().__init__(
            title="PTC Network",
            width=960,
            height=600,
            enemy_count=0,
            world_manifest=replace(definition, player_mode="ON_FOOT", controlled_entity=pilot_id),
        )
        self.connection = connection
        self.interpolation_ms = interpolation_ms
        self.histories = {}
        try:
            self.network_scene = recovery_view(self)
            verify_local_projection(self, self.network_scene)
            connection.open()
        except BaseException:
            self.world.terrain.dataset.close()
            raise
        self.title = f"PTC Network {connection.session[:8]} (WASD)"
        self.player_control.space.interactive_obstacles = self.network_scene.named_obstacles
        self.authored_views = (
            dict(self.world.scene.instances)
            | self.network_scene.objects
            | {"trolley": self.network_scene.towable}
        )
        self.world.live_entities[connection.avatar] = self.world.live_entities.pop(pilot_id)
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
        objects, samples = self.connection.presentation()
        remote = {
            identity: row
            for identity, row in objects.items()
            if identity != self.connection.avatar and row["lifetime"] == Lifetime.SESSION
        }
        for identity in self.histories.keys() - remote.keys():
            del self.histories[identity]
        views = []
        now = self.connection.server_time_ms()
        for identity, row in remote.items():
            if identity not in self.histories:
                self.histories[identity] = MotionHistory(self.interpolation_ms)
            history = self.histories[identity]
            for received in samples.get(identity, ()):
                history.append(received)
            history.append(row)
            state = history.sample(now)
            transform = matrix(state["orientation"])
            transform[:3, 3] = state["position"]
            views.append((transform, state["clip"], state["tick"] / 120))
        # Read-only compatibility view. The server can publish on-change fixture state,
        # but the network client exposes no interaction or inventory commands.
        for identity, row in objects.items():
            if row["replication"] == "on_change" and "progress" in row["state"]:
                obj = self.authored_views[identity]
                progress = row["state"]["progress"]
                if progress != obj.progress:
                    obj.progress = progress
                    self.network_scene.revision += 1
        self.renderer.remote_pilots = views
