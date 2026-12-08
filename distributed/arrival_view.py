"""Client-side view of the existing Arrival recovery scene."""

import numpy as np

from game.equipment import RecoveryScene
from game.pilot_limits import VEHICLE_INTERACTION_REACH

from .catalog import (
    ARRIVAL,
    MAX_SESSIONS,
    PROJECTION,
    fingerprint,
    read,
    spawn_position,
    yaw_quaternion,
)


def recovery_view(game):
    scene = RecoveryScene(
        ARRIVAL / "objects.json",
        ARRIVAL / "recovery.json",
        game.world.scene.definition,
        use_test_placement=True,
    )
    scene.configure_towing(game)
    scene.bind(game.world.ground_vehicles, game.player_control._pilot)
    return scene


def rounded(value, decimals=6):
    numbers = np.round(value, decimals)
    return np.where(numbers == 0, 0.0, numbers).tolist()


def projection(game, scene):
    poses = {}
    for identity, placement in game.world.scene.instances.items():
        forward = placement.forward
        heading = np.degrees(np.arctan2(forward[0], forward[2]))
        live = game.world.live_entities.get(identity)
        position = (
            live.position
            if placement.definition.asset.kind in {"aircraft", "ground_vehicle"}
            else placement.position
        )
        poses[identity] = {
            "position": rounded(position),
            "orientation": rounded(yaw_quaternion(heading), 9),
        }
    for identity, obj in scene.objects.items():
        position = scene._point(obj)
        low, high = scene._bounds(obj)
        poses[identity] = {
            "position": rounded(position),
            "bounds": rounded([low, high]),
        }
    poses["trolley"]["position"] = rounded(scene.towable.position)
    poses["trolley"]["orientation"] = rounded(yaw_quaternion(np.degrees(scene.towable.heading)), 9)
    return poses


def collision_fingerprint(game, scene):
    return fingerprint(
        {
            "walk_boxes": rounded(game.world.ground.boxes),
            "terrain_masks": rounded(game.world.environment.protected_footprints),
            "trolley": [[rounded(value) for value in proxy] for proxy in scene.towable.proxies],
            "trolley_wheels": rounded(scene.towable.wheels),
            "trolley_radii": rounded(scene.towable.radii),
            "battery_attachment": rounded(scene.battery_attachment),
            "jeep_anchors": {
                key: rounded(value) for key, value in game.world.ground_vehicles[0].anchors.items()
            },
        }
    )


def pilot_spawns(game, trolley_position):
    rows = []
    for slot in range(MAX_SESSIONS):
        position = spawn_position(trolley_position, slot)
        position[1] = float(game.world.ground.height(position))
        rows.append(position)
    return rows


def verify_local_projection(game, scene):
    exported = read(PROJECTION)
    if (
        projection(game, scene) != exported["poses"]
        or pilot_spawns(game, exported["poses"]["trolley"]["position"]) != exported["pilot_spawns"]
        or collision_fingerprint(game, scene) != exported["collision_sha256"]
        or fingerprint(collision_projection(game, scene)) != exported["headless_collision_sha256"]
        or station_projection(game) != exported["stations"]
    ):
        raise ValueError("Incompatible local Arrival collision or placement projection.")


def station_projection(game):
    jeep = next(
        vehicle for vehicle in game.world.ground_vehicles if vehicle.identity == "hangar-jeep"
    )
    low, high = jeep.chassis_bounds()
    low[1] = min(low[1], -jeep.ride_height)
    return {
        jeep.identity: [
            {
                "id": "driver",
                "position": rounded(jeep.anchors["DriverSeat"]),
                "orientation": [0, 0, 0, 1],
                "entries": {name: rounded(jeep.anchors[name]) for name in ("Entry.L", "Entry.R")},
                "exits": {name: rounded(jeep.anchors[name]) for name in ("Exit.L", "Exit.R")},
                "presentation": "seated",
                "eligibility": "supported_parked",
                "capabilities": ["drive"],
                "policy": "exclusive",
                "authorization": "character_lease",
                "reach": VEHICLE_INTERACTION_REACH,
                "supported": bool(jeep.safely_supported(game.world.ground)),
                "running_gear": {
                    "axles": rounded(jeep.axles),
                    "radii": rounded(jeep._radii),
                    "heights": rounded(jeep.wheel_heights),
                    "chassis_low": rounded(low),
                    "chassis_high": rounded(high),
                    "exit_speed": jeep.exit_speed,
                },
            }
        ]
    }


def collision_projection(game, scene):
    from .collision import ARRIVAL_BOUNDS, VERSION

    ground = game.world.ground
    terrain = game.world.terrain
    space = game.player_control.space
    xmin, xmax, zmin, zmax = ARRIVAL_BOUNDS
    grid = int(ground.parameters.terrain_grid)
    x, z = np.meshgrid(np.arange(xmin, xmax + 1, grid), np.arange(zmin, zmax + 1, grid))
    proxies = []

    def add(identity, lo, hi, travel=(0, 0, 0), moving=False):
        if lo[0] <= xmax and hi[0] >= xmin and lo[2] <= zmax and hi[2] >= zmin:
            proxies.append([identity, rounded(lo), rounded(hi), rounded(travel), moving])

    for index, (lo, hi) in enumerate(ground.boxes):
        add(f"terrain:{index}", lo, hi)
    for obj in scene.objects.values():
        if scene.solid(obj) and scene.visible(obj) and obj.identity != "trolley":
            travel = obj.spec.get("travel", (0, 0, 0))
            moving = obj.spec["type"] in {"door", "gate", "drawer", "panel"} and any(travel)
            add(
                obj.identity,
                *scene._bounds(obj),
                travel=travel if moving else (0, 0, 0),
                moving=moving,
            )
    for index, box in enumerate(scene.towable.collision_boxes()):
        add(f"trolley:{index}", *box.bounds())
    add("tc167:parked", *space.vehicle_bounds())
    for access in space.other_vehicles:
        vehicle = access.vehicle
        lower, upper = vehicle.chassis_bounds()
        lower[1] = min(lower[1], -vehicle.ride_height)
        pose = vehicle.model_matrix()
        axes = pose[:3, :3]
        center = pose[:3, 3] + axes @ ((lower + upper) / 2)
        extent = np.abs(axes) @ ((upper - lower) / 2)
        add(f"parked:{access.identity}", center - extent, center + extent)
    return {
        "version": VERSION,
        "bounds": ARRIVAL_BOUNDS,
        "grid": grid,
        "heights": rounded(terrain.heights(x, z)),
        "grading": [terrain.compatibility.clearance, terrain.compatibility.join_smoothing],
        "floors": rounded(ground.environment.walkable_floors),
        "footprints": rounded(terrain.compatibility.footprints),
        "proxies": proxies,
    }
