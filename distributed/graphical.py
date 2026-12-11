"""Graphical pilot and Jeep authority adapter for the shared world."""

import math
from dataclasses import replace

import numpy as np

from engine.game import Game
from engine.quaternion import matrix
from game.building_package import package_for
from game.pilot_limits import PILOT_EYE_HEIGHT, PILOT_TICK_HZ
from game.player_control import ControlMode
from game.world_manifest import load_manifest

from .arrival_view import recovery_view, verify_local_projection
from .catalog import ARRIVAL, Lifetime, load_collision
from .collision import CollisionWorld
from .interpolation import MotionHistory
from .stations import multiply, transform


def placement(state):
    pose = matrix(state["orientation"])
    pose[:3, 3] = state["position"]
    return pose


def chassis_attitude(vehicle):
    side = vehicle.model_matrix()[:3, 0]
    bank = math.atan2(side[1] / math.cos(vehicle.pitch), side @ vehicle.side)
    yaw, pitch, bank = vehicle.heading / 2, -vehicle.pitch / 2, bank / 2
    return multiply(
        multiply([0, math.sin(yaw), 0, math.cos(yaw)], [math.sin(pitch), 0, 0, math.cos(pitch)]),
        [0, 0, math.sin(bank), math.cos(bank)],
    )


def restore_vehicle(vehicle, state):
    basis = matrix(state["orientation"])[:3, :3]
    side, _, forward = basis.T
    vehicle.position[:] = state["position"]
    vehicle.heading = math.atan2(forward[0], forward[2])
    vehicle.pitch = math.asin(max(-1, min(1, forward[1])))
    vehicle.roll = math.atan2(side[1], math.cos(vehicle.pitch) ** 2 * (side @ vehicle.side))
    vehicle.velocity[:] = state["linear_velocity"]
    vehicle.speed = float(vehicle.velocity @ vehicle.forward)
    vehicle.vertical_speed = float(vehicle.velocity[1])
    vehicle.steering = state["steering"]
    vehicle.wheel_spin[:] = state["wheel_spin"]
    vehicle.wheel_heights[:] = state["wheel_heights"]
    vehicle.parking_brake = state["parking_brake"]


def angular_rate(previous, current, seconds):
    delta = multiply(current, [-previous[0], -previous[1], -previous[2], previous[3]])
    if delta[3] < 0:
        delta = [-v for v in delta]
    length = math.hypot(*delta[:3])
    scale = 2 * math.atan2(length, delta[3]) / (length * seconds) if length else 0
    return [v * scale for v in delta[:3]]


class NetworkGame(Game):
    control_help = (
        "Network pilot: W/S walk, A/D turn, Q/E strafe, Shift run, Space jump, "
        "Enter use Jeep driver station, P parking brake, Space brake while driving, Esc disconnect."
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
        configured = package_for()
        building_proxies = {row[0] for row in configured[0]["collision"]} if configured else set()
        self.additional_static_proxies = [
            proxy
            for name, proxy in self.collision.proxies.items()
            if (name.startswith("parked:") and name != "parked:hangar-jeep")
            or name in building_proxies
        ]
        self.authored_views = (
            dict(self.world.scene.instances)
            | self.network_scene.objects
            | {"trolley": self.network_scene.towable}
        )
        self.world.live_entities[connection.avatar] = self.world.live_entities.pop(pilot_id)
        local = connection.snapshot()[connection.avatar]
        row = local["state"]
        self.local_epoch = local["epoch"]
        self.station_revisions = {}
        self.jeep = self.player_control.registry["hangar-jeep"].vehicle
        self.jeep_history = MotionHistory(interpolation_ms)
        self.driver_tick = self.driver_sequence = 0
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
        pilot = control._pilot
        camera = self.pedestrian_camera
        objects, samples = self.connection.presentation()
        for identity, row in objects.items():
            if row.get("stations") and self.station_revisions.get(identity) != row["revision"]:
                occupancy = row.get("occupancy")
                occupant = occupancy["avatar"] if occupancy else "vacant"
                print(
                    f"STATION REPLICA {identity} revision={row['revision']} occupant={occupant} "
                    f"position={row['state']['position']} "
                    f"orientation={row['state']['orientation']}",
                    flush=True,
                )
                self.station_revisions[identity] = row["revision"]
        # Fixture state is coordinator-owned.
        for identity, row in objects.items():
            if row["replication"] == "on_change" and "progress" in row["state"]:
                obj = self.authored_views[identity]
                progress = row["state"]["progress"]
                locked = row["state"]["locked"]
                if (progress, locked) != (obj.progress, obj.locked):
                    obj.progress = progress
                    obj.locked = locked
                    self.network_scene.revision += 1
        local = objects[self.connection.avatar]
        occupied = local.get("occupancy")
        jeep_row = objects[self.jeep.identity]
        for received in samples.get(self.jeep.identity, ()):
            self.jeep_history.append(received)
        self.jeep_history.append(jeep_row)
        jeep_state = self.jeep_history.sample(self.connection.server_time_ms())
        if not occupied:
            restore_vehicle(self.jeep, jeep_state)
        if local["epoch"] != self.local_epoch:
            self.local_epoch = local["epoch"]
            old_camera = (
                self.driving_camera if control.mode is ControlMode.GROUND_VEHICLE else camera
            )
            if occupied:
                restore_vehicle(self.jeep, jeep_row["state"])
                self.jeep._time = 0.0
                self.driver_tick = self.driver_sequence = 0
                access = control.registry[self.jeep.identity]
                access.activate(pilot, control.space)
                control.selected, control.pilot = access, None
                control.mode = ControlMode.GROUND_VEHICLE
                self.driving_camera.aspect = old_camera.aspect
                self.driving_camera.begin(self.jeep)
            else:
                if control.selected:
                    control.selected.deactivate(control.space)
                control.selected, control.pilot = None, pilot
                control.mode = ControlMode.ON_FOOT
                self.restore_pilot(local["state"])
                camera.aspect = old_camera.aspect
                camera.begin(pilot)
            self.correction_time = 0
        outcome = self.connection.take_station_outcome()
        if outcome:
            control.message = (
                ("DRIVER STATION OCCUPIED" if occupied else "DRIVER STATION RELEASED")
                if outcome["accepted"]
                else outcome["code"].replace("_", " ").upper()
            )
        if self.input.interact_pressed:
            self.interact_station(objects, pilot, occupied)
        if occupied:
            camera = self.driving_camera
        self.camera_input.apply(camera)
        if occupied:
            if not self.connection.station_pending():
                self.predict_jeep(dt, occupied["grant"])
            camera.observe(self.jeep, control.space, dt)
        else:
            if not self.connection.station_pending() and not self.connection.restore_pending(
                self.restore_pilot
            ):
                self.predict(pilot, control.space, dt)
            camera.observe(pilot, control.space, dt)
        self.renderer.pilot_display_offset = self.correction_offset * (self.correction_time / 0.15)
        self.correction_time = max(0.0, self.correction_time - dt)
        self.renderer.camera = camera
        remote = {
            identity: row
            for identity, row in objects.items()
            if identity != self.connection.avatar
            and row["lifetime"] == Lifetime.SESSION
            and not row.get("building")
        }
        for identity in self.histories.keys() - remote.keys():
            del self.histories[identity]
        views, seated = [], []
        now = self.connection.server_time_ms()
        for identity, row in remote.items():
            if row.get("occupancy"):
                self.histories.pop(identity, None)
                seat = self.jeep.model_matrix()
                seat[:3, 3] = self.jeep.anchor("DriverSeat")
                seated.append(seat)
                continue
            if identity not in self.histories:
                self.histories[identity] = MotionHistory(self.interpolation_ms)
            history = self.histories[identity]
            for received in samples.get(identity, ()):
                history.append(received)
            history.append(row)
            state = history.sample(now)
            views.append((placement(state), state["clip"], state["tick"] / PILOT_TICK_HZ))
        self.renderer.remote_pilots = views
        self.renderer.station_pilots = seated

    def predict_jeep(self, dt, grant):
        jeep = self.jeep
        before = chassis_attitude(jeep)
        ticks = self.drive_ground_vehicle(jeep, dt)
        if not ticks:
            return
        self.driver_tick += ticks
        self.driver_sequence += 1
        attitude = chassis_attitude(jeep)
        self.connection.publish_vehicle(
            {
                "sequence": self.driver_sequence,
                "tick": self.driver_tick,
                "position": jeep.position.tolist(),
                "orientation": attitude,
                "linear_velocity": jeep.velocity.tolist(),
                "angular_velocity": angular_rate(before, attitude, ticks / PILOT_TICK_HZ),
                "steering": float(jeep.steering),
                "wheel_spin": [float(x) if x < math.tau else 0.0 for x in jeep.wheel_spin],
                "wheel_heights": jeep.wheel_heights.tolist(),
                "parking_brake": jeep.parking_brake,
                "supported": bool(jeep.safely_supported(self.player_control.space.ground)),
            },
            grant,
        )

    def interact_station(self, objects, pilot, occupied):
        if occupied:
            self.connection.request_station(occupied["object_id"], occupied["station_id"])
            return
        eye = pilot.position + (0, PILOT_EYE_HEIGHT, 0)
        choices = [
            (distance, identity, station["id"])
            for identity, row in objects.items()
            for station in row.get("stations", ())
            if (
                distance := min(
                    math.dist(eye, transform(row["state"], anchor))
                    for anchor in station["entries"].values()
                )
            )
            <= station["reach"]
        ]
        if not choices:
            self.player_control.message = "NO DRIVER STATION IN REACH"
            return
        _, object_id, station_id = min(choices)
        self.connection.request_station(object_id, station_id)

    def named_obstacles(self, lo, hi):
        yield from self.network_scene.named_obstacles(lo, hi)
        for proxy in self.additional_static_proxies:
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
        strafe = self.input.pilot_lateral
        pilot.update(dt, space, advance, run, jump, steer=steer, strafe=strafe)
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
            inputs=(dt, advance, run, jump, steer, strafe),
        )
