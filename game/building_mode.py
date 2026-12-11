"""A floor-constrained interior and its local activity state."""

import hashlib
import math
import time
from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import PurePosixPath
from random import Random

import numpy as np

from distributed.catalog import yaw_quaternion
from distributed.interior import Navigation, load_configuration
from distributed.interpolation import MotionHistory
from distributed.reconciliation import PedestrianPrediction
from engine.asset_paths import asset_path
from engine.gltf_loader import load_glb
from engine.model import trs
from engine.pilot_asset import PilotAsset
from game.building_package import package_for
from game.camera_policy import CameraObstruction
from game.interactive import interaction_clear
from game.pedestrian import INDOOR, STEP, Intent, LevelSpace, State, step
from game.player_control import EYE_HEIGHT, RADIUS, Pilot
from game.spatial import room_frame


class Floor:
    def __init__(self, model, name):
        node = model.find_node(name)
        if not node.meshes:
            raise ValueError("Building floor must have geometry")
        self.matrix = node.world_matrix.copy()
        axes = self.matrix[:3, :3]
        if not np.allclose(axes[1, [0, 2]], 0) or not np.allclose(axes[[0, 2], 1], 0):
            raise ValueError("Building floor must have a horizontal upper surface")
        planar = axes[:, [0, 2]]
        if abs(planar[:, 0] @ planar[:, 1]) > 1e-7:
            raise ValueError("Sheared building floors are unsupported")
        self.inverse = np.linalg.inv(self.matrix)
        points = np.concatenate([model.primitives[index].positions for index in node.meshes])
        self.low, self.high = points.min(0), points.max(0)
        top = self.matrix @ np.array((0, self.high[1], 0, 1))
        bottom = self.matrix @ np.array((0, self.low[1], 0, 1))
        self.elevation = max(top[1], bottom[1])
        self.ground = self
        self.scale = np.linalg.norm(planar, axis=0)

    def blocked(self, point, radius=RADIUS, **_):
        local = (self.inverse @ np.r_[point, 1.0])[[0, 2]]
        inset = radius / self.scale
        return bool(
            np.any(local < self.low[[0, 2]] + inset) or np.any(local > self.high[[0, 2]] - inset)
        )

    def at_floor(self, point):
        point = np.array(point)
        point[1] = self.elevation
        if self.blocked(point):
            raise ValueError(f"Interior position is outside the walkable floor: {point}")
        return point

    def support(self, *_):
        return self.elevation

    terrain = height = support

    def normal(self, _):
        return (0, 1, 0)


def door_target(pilot, target, reach, space=None):
    if pilot is None or not pilot.grounded:
        return False
    eye = pilot.position + (0, EYE_HEIGHT, 0)
    delta = np.asarray(target) - eye
    horizontal = np.linalg.norm(delta[[0, 2]])
    return bool(
        np.linalg.norm(delta) <= reach
        and (horizontal < 0.1 or pilot.forward @ delta >= 0.35 * horizontal)
        and (space is None or interaction_clear(space, eye, target))
    )


@dataclass(frozen=True)
class Room:
    definition: object
    exterior: object
    interior: object
    floor: Floor
    door: np.ndarray
    entry: np.ndarray
    direction: np.ndarray
    markers: dict
    actor: PilotAsset
    player: PilotAsset
    scopes: tuple | None = None


def load_room(definition, *, authoritative=False):
    configured = package_for(definition.identity)
    if configured:
        package, asset = configured
        projection = package["room"]
        model = load_glb(asset, convert_coordinates=False, load_base_color_textures=True)
        floor = Floor(model, package["floor_node"])
        markers = {name: floor.at_floor(point) for name, point in projection["markers"].items()}
        return Room(
            definition,
            model,
            model,
            floor,
            np.array(projection["door"]),
            np.array(projection["entry"]),
            np.array(projection["direction"]),
            markers,
            PilotAsset(asset_path(definition.actor_asset)),
            PilotAsset(asset_path("models/characters/female_pilot.glb")),
            (package["exterior"], package["interior"]),
        )
    if authoritative:
        projection, _ = load_configuration()
        with asset_path(definition.interior).open("rb") as stream:
            if (
                projection["building"] != definition.identity
                or hashlib.file_digest(stream, "sha256").hexdigest() != projection["asset_sha256"]
            ):
                raise ValueError(
                    "Interior geometry differs from the approved navigation projection"
                )
    exterior = load_glb(
        asset_path(definition.exterior), convert_coordinates=False, load_base_color_textures=True
    )
    interior = (
        exterior
        if definition.interior == definition.exterior
        else load_glb(
            asset_path(definition.interior),
            convert_coordinates=False,
            load_base_color_textures=True,
        )
    )
    yaw = math.radians(definition.yaw) / 2
    exterior_transform = trs(definition.position, (0, math.sin(yaw), 0, math.cos(yaw)))
    authored_door = exterior.find_node(definition.entrance).world_matrix[:, 3]
    if not np.allclose(
        (exterior_transform @ authored_door)[:3], definition.door_center, rtol=0, atol=0.002
    ):
        raise ValueError("Exterior door does not match the approved portal projection")
    floor = Floor(interior, definition.floor)
    door_node = interior.find_node(definition.entrance)
    if not door_node.meshes:
        raise ValueError("Building door has no visible geometry")
    door = door_node.world_matrix[:3, 3].copy()
    center = floor.matrix[:3, 3] - door
    center[1] = 0
    direction = center / np.linalg.norm(center)
    entry = floor.at_floor(door + direction * definition.interior_offset)
    for wall in definition.walls:
        if not interior.find_node(wall).meshes:
            raise ValueError(f"Building wall has no geometry: {wall}")
    markers = {}
    for name in definition.activities:
        node = interior.find_node(name)
        if node.meshes:
            raise ValueError(f"Building activity marker must be an empty: {name}")
        markers[name] = floor.at_floor(node.world_matrix[:3, 3])
    if len(markers) < 2:
        raise ValueError("An activity loop needs at least two markers")
    actor = PilotAsset(asset_path(definition.actor_asset))
    player = PilotAsset(asset_path("models/characters/female_pilot.glb"))
    return Room(
        definition, exterior, interior, floor, door, entry, direction, markers, actor, player
    )


class ActivityPhase(Enum):
    SELECT_DESTINATION = auto()
    WALKING = auto()
    IDLE = auto()


class ActivityController:
    def __init__(self, markers, random=None, *, space=None):
        self.markers = markers
        self.random = random or Random()
        self.position = next(iter(markers.values())).copy()
        self.heading = 0.0
        self.destination = None
        self.space = space or LevelSpace(float(self.position[1]))
        self.state = State(tuple(self.position), 0.0)
        self.accumulator = 0.0
        self.policy = replace(INDOOR, walk_speed=1.3)
        self.phase = ActivityPhase.SELECT_DESTINATION
        self.remaining = self.elapsed = 0.0

    @property
    def clip(self):
        return "Walk" if self.phase is ActivityPhase.WALKING else "Idle"

    def update(self, dt):
        if self.phase is ActivityPhase.SELECT_DESTINATION:
            self.destination = self.random.choice(
                [
                    key
                    for key, point in self.markers.items()
                    if key != self.destination and not np.array_equal(point, self.position)
                ]
            )
            self.phase = ActivityPhase.WALKING
            self.elapsed = 0.0
        elif self.phase is ActivityPhase.WALKING:
            waypoint = tuple(self.markers[self.destination][::2])
            self.accumulator += dt
            while self.accumulator + 1e-10 >= STEP:
                self.state = step(
                    self.state, Intent(advance=1, waypoint=waypoint), self.space, self.policy
                )
                self.position[:] = self.state.position
                self.heading = self.state.heading
                self.accumulator -= STEP
                if self.state.position[::2] == waypoint:
                    self.state = State(self.state.position, self.heading)
                    self.phase = ActivityPhase.IDLE
                    self.remaining = self.random.uniform(1, 2)
                    self.elapsed = self.accumulator = 0.0
                    break
        else:
            self.remaining -= dt
            if self.remaining <= 0:
                self.phase = ActivityPhase.SELECT_DESTINATION
        self.elapsed += dt


class BuildingMode:
    def __init__(self, room, renderer, camera, connection=None, *, camera_space=None):
        self.room, self.renderer, self.camera = room, renderer, camera
        self.camera.obstruction = room.definition.camera_obstruction
        self.camera_space = camera_space
        if self.camera.obstruction is CameraObstruction.GEOMETRY and camera_space is None:
            raise ValueError("An enclosed room camera requires a geometry obstruction query")
        self.connection = connection
        self.bob = ActivityController(room.markers) if connection is None else None
        self.histories = {}
        self.presented = {}
        self.room_sample = None
        self.replicated = []
        self.prediction = PedestrianPrediction()
        self.navigation = Navigation(load_configuration()[0]) if connection is not None else None
        self.space = (
            LevelSpace(self.navigation.height, self.navigation.clear)
            if self.navigation is not None
            else None
        )
        self.pilot = Pilot(room.entry, room.direction)
        self.updates = 0
        self.animation_dt = 0.0

    def activate(self):
        self.prediction = PedestrianPrediction()
        self.pilot = Pilot(self.room.entry, self.room.direction)
        self.camera.begin(self.pilot)
        self.camera.observe(self.pilot, self.camera_space, 0.1)

    def suspend(self):
        self.renderer.reset_actor_playback()
        self.histories.clear()
        self.presented.clear()
        self.room_sample = None
        self.replicated.clear()

    def update_authoritative(self, dt, inputs, paused=False):
        frame = self.connection.interior_snapshot()
        if frame is None or frame["building"] != self.room.definition.identity:
            return
        self.room_sample = frame
        visible = set()
        self.replicated = []
        self.presented = {}
        now = self.connection.clock.estimate(time.monotonic() * 1000, frame["time_ms"])
        self.pilot.elapsed += dt
        for row in frame["occupants"]:
            identity = row["id"]
            yaw = row["yaw"]
            clip = "Walk" if row["moving"] else "Idle"
            if identity == self.connection.avatar:
                prediction = self.prediction
                prediction.reconcile(self.connection.instance, frame["frame_id"], row, self.space)
                intent = Intent(inputs.pilot_advance, inputs.pilot_strafe, inputs.pilot_lateral)
                prediction.advance(dt, intent, self.space, paused=paused)
                state = prediction.state
                self.pilot.position[:] = state.position
                self.pilot.forward[:] = (math.sin(state.heading), 0, math.cos(state.heading))
                self.pilot.velocity[:] = state.velocity if not paused else (0, 0, 0)
                self.pilot.grounded = state.grounded
                self.pilot.clip = prediction.clip
                continue
            visible.add(identity)
            history = self.histories.setdefault(identity, MotionHistory())
            history.append(
                {
                    "frame_id": room_frame(frame["building"], frame["zone"]),
                    "epoch": row["epoch"],
                    "revision": row["revision"],
                    "time_ms": frame["time_ms"],
                    "state": {
                        "position": row["position"],
                        "orientation": yaw_quaternion(math.degrees(yaw)),
                        "clip": clip,
                        "tick": row.get("tick", 0),
                    },
                }
            )
            pose = history.sample(now)
            self.presented[identity] = pose["position"]
            _, y, _, w = pose["orientation"]
            asset = (
                self.room.actor
                if row["asset"] == PurePosixPath(self.room.definition.actor_asset).stem
                else self.room.player
            )
            self.replicated.append(
                (
                    (identity, row["epoch"]),
                    asset,
                    pose["position"],
                    2 * math.atan2(y, w),
                    pose["clip"],
                )
            )
        self.histories = {
            identity: history for identity, history in self.histories.items() if identity in visible
        }
        if not paused and (batch := self.prediction.batch()):
            self.connection.send_interior("interior_input", **batch)

    def update(self, dt, game, *, paused=False):
        self.animation_dt = dt
        inputs = game.input
        if self.connection is not None:
            self.update_authoritative(dt, inputs, paused)
        else:
            self.pilot.update(
                dt,
                self.room.floor,
                inputs.pilot_advance,
                steer=inputs.pilot_strafe,
                strafe=inputs.pilot_lateral,
                policy=INDOOR,
            )
            self.bob.update(dt)
        game.camera_input.apply(self.camera)
        self.camera.observe(self.pilot, self.camera_space, dt)
        self.updates += 1

    def render(self):
        return self.renderer.interior(self)
