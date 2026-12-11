"""Shared building identity and approved portal configuration."""

from dataclasses import dataclass, replace

from game.building_package import package_for
from game.camera_policy import CameraObstruction


@dataclass(frozen=True)
class BuildingDefinition:
    identity: str
    name: str
    exterior: str
    interior: str
    position: tuple
    yaw: float
    entrance: str
    door_center: tuple
    exit_position: tuple
    interior_offset: float
    floor: str
    walls: tuple
    activities: tuple
    actor_asset: str
    background: tuple
    shader: tuple
    reach: float = 2.3
    camera_obstruction: CameraObstruction = CameraObstruction.GEOMETRY


BOBS_OVEN = BuildingDefinition(
    "bobs-oven",
    "Bob's Oven",
    "models/buildings/bakers_shop.glb",
    "models/buildings/bakers_shop.glb",
    (386.0, 0.0, 4475.0),
    0.0,
    "door",
    (389.379724, 1.388308, 4474.705552),
    (390.35, 0.0, 4474.705552),
    0.9,
    "floor",
    ("walls",),
    ("table", "ingredients", "water", "oven", "counter"),
    "models/characters/baker_bob.glb",
    (0.07, 0.075, 0.085, 1.0),
    ("building.vert", "building.frag"),
    camera_obstruction=CameraObstruction.UNRESTRICTED,
)


def configured_definition(definition):
    configured = package_for(definition.identity)
    if configured is None:
        return definition
    package, _ = configured
    return replace(
        definition,
        door_center=tuple(package["portal_center"]),
        exit_position=tuple(package["exit_position"]),
    )


BUILDINGS = {BOBS_OVEN.identity: configured_definition(BOBS_OVEN)}
