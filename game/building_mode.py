"""A floor-constrained interior and its local activity state."""

import math
from dataclasses import dataclass
from enum import Enum, auto
from random import Random

import numpy as np

from engine.asset_paths import asset_path
from engine.gltf_loader import load_glb
from engine.model import trs
from engine.pilot_asset import PilotAsset
from game.interactive import interaction_clear
from game.player_control import EYE_HEIGHT, RADIUS, PedestrianSpace, Pilot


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
    camera_distance = PedestrianSpace.camera_distance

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


def load_room(definition):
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
    def __init__(self, markers, random=None):
        self.markers = markers
        self.random = random or Random()
        self.position = next(iter(markers.values())).copy()
        self.heading = 0.0
        self.destination = None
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
            offset = self.markers[self.destination] - self.position
            distance = np.linalg.norm(offset)
            self.heading = float(np.arctan2(offset[0], offset[2]))
            if distance <= 1.3 * dt:
                self.position[:] = self.markers[self.destination]
                self.phase = ActivityPhase.IDLE
                self.remaining = self.random.uniform(1, 2)
                self.elapsed = 0.0
            elif distance:
                self.position += offset * (1.3 * dt / distance)
        else:
            self.remaining -= dt
            if self.remaining <= 0:
                self.phase = ActivityPhase.SELECT_DESTINATION
        self.elapsed += dt


class BuildingMode:
    def __init__(self, room, renderer, camera):
        self.room, self.renderer, self.camera = room, renderer, camera
        self.bob = ActivityController(room.markers)
        self.pilot = Pilot(room.entry, room.direction)
        self.updates = 0

    def activate(self):
        self.pilot = Pilot(self.room.entry, self.room.direction)
        self.camera.begin(self.pilot)
        self.camera.observe(self.pilot, self.room.floor, 0.1)

    def suspend(self):
        pass

    def update(self, dt, game):
        inputs = game.input
        self.pilot.update(
            dt,
            self.room.floor,
            inputs.pilot_advance,
            inputs.pilot_run,
            inputs.pilot_jump,
            steer=inputs.pilot_strafe,
        )
        self.bob.update(dt)
        game.camera_input.apply(self.camera)
        self.camera.observe(self.pilot, self.room.floor, dt)
        self.updates += 1

    def render(self):
        return self.renderer.interior(self)
