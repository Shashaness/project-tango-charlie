"""Pilot-only graphical adapter. Existing local simulation stays on the client."""

import math
from dataclasses import replace

import numpy as np

from engine.game import Game
from engine.quaternion import matrix
from game.pilot_limits import PILOT_TICK_HZ
from game.world_manifest import load_manifest

from .arrival_view import recovery_view, verify_local_projection
from .catalog import ARRIVAL, Lifetime, load_collision
from .collision import CollisionWorld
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
            self.collision = CollisionWorld(load_collision())
            connection.open()
        except BaseException:
            self.world.terrain.dataset.close()
            raise
        self.title = f"PTC Network {connection.session[:8]} (WASD)"
        self.player_control.space.interactive_obstacles = self.named_obstacles
        self.player_control.space.pedestrian_bounds = self.collision.contains
        self.parked_proxies = [
            proxy for name, proxy in self.collision.proxies.items() if name.startswith("parked:")
        ]
        self.authored_views = (
            dict(self.world.scene.instances)
            | self.network_scene.objects
            | {"trolley": self.network_scene.towable}
        )
        self.world.live_entities[connection.avatar] = self.world.live_entities.pop(pilot_id)
        row = connection.snapshot()[connection.avatar]["state"]
        pilot = self.player_control.pilot
        pilot.position[:] = row["position"]
        pilot.forward[:] = matrix(row["orientation"])[:3, 2]
        self.pedestrian_camera.begin(pilot)
        self.sequence = 0
        self.correction_offset = pilot.position * 0
        self.correction_time = 0.0

    def update(self, dt):
        if self.connection.failure is not None:
            raise ConnectionError(self.connection.failure)
        dt = min(dt, 0.1)
        control = self.player_control
        pilot = control.pilot
        camera = self.pedestrian_camera
        objects, samples = self.connection.presentation()
        # Read-only compatibility view. The server can publish on-change fixture state,
        # but the network client exposes no interaction or inventory commands.
        for identity, row in objects.items():
            if row["replication"] == "on_change" and "progress" in row["state"]:
                obj = self.authored_views[identity]
                progress = row["state"]["progress"]
                locked = row["state"]["locked"]
                if (progress, locked) != (obj.progress, obj.locked):
                    obj.progress = progress
                    obj.locked = locked
                    self.network_scene.revision += 1
        self.camera_input.apply(camera)
        if not self.connection.restore_pending(self.restore_pilot):
            self.predict(pilot, control.space, dt)
        self.renderer.pilot_display_offset = self.correction_offset * (self.correction_time / 0.15)
        self.correction_time = max(0.0, self.correction_time - dt)
        camera.observe(pilot, control.space, dt)
        self.renderer.camera = camera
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
            views.append((transform, state["clip"], state["tick"] / PILOT_TICK_HZ))
        self.renderer.remote_pilots = views

    def named_obstacles(self, lo, hi):
        yield from self.network_scene.named_obstacles(lo, hi)
        for proxy in self.parked_proxies:
            if all(a <= d and b >= c for a, b, c, d in zip(proxy.lower, proxy.upper, lo, hi)):
                yield proxy.identity, np.asarray(proxy.lower), np.asarray(proxy.upper)

    def restore_pilot(self, state):
        pilot = self.player_control.pilot
        position_before = pilot.position.copy()
        pilot.restore_checkpoint(
            state["position"],
            matrix(state["orientation"])[:3, 2],
            state["linear_velocity"],
            state["tick"],
            state["clip"],
            self.player_control.space,
        )
        self.correction_offset = position_before - pilot.position
        distance = math.hypot(*self.correction_offset)
        self.correction_time = 0.15 if distance <= 0.25 else 0.0
        return distance

    def predict(self, pilot, space, dt):
        heading = pilot.heading
        elapsed = pilot.elapsed
        advance = self.input.pilot_advance
        run = self.input.pilot_run
        jump = self.input.pilot_jump
        steer = self.input.pilot_strafe
        pilot.update(dt, space, advance, run, jump, steer=steer)
        yaw = pilot.heading
        simulated = pilot.elapsed - elapsed
        self.sequence += 1
        self.connection.publish(
            {
                "sequence": self.sequence,
                "tick": round(pilot.elapsed * PILOT_TICK_HZ),
                "position": pilot.position.tolist(),
                "orientation": [0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
                "linear_velocity": pilot.velocity.tolist(),
                "angular_velocity": [
                    0,
                    math.remainder(yaw - heading, math.tau) / simulated if simulated else 0,
                    0,
                ],
                "clip": pilot.clip,
            },
            inputs=(dt, advance, run, jump, steer),
        )
