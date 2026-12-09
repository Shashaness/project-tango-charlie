"""Export the reviewed headless navigation projection of Bob's Oven."""

import hashlib
import json

import numpy as np

from distributed.interior import WALL_INSET
from engine.asset_paths import asset_path
from game.building_definitions import BOBS_OVEN
from game.building_mode import load_room
from game.pilot_limits import PILOT_HEIGHT, PILOT_RADIUS

FURNITURE = (
    "door",
    "ingredients_shelf",
    "water_reclimation_unit",
    "bobs_oven",
    "bakers_counter",
    "bakers_table",
)


def bounds(model, name):
    node = model.find_node(name)
    points = np.concatenate([model.primitives[index].positions for index in node.meshes])
    world = points @ node.world_matrix[:3, :3].T + node.world_matrix[:3, 3]
    return [world.min(axis=0).tolist(), world.max(axis=0).tolist()]


def review_wall_clearance(room, floor_bounds):
    """Reject wall triangles that could enter a pedestrian's protected floor volume."""
    floor_low, floor_high = map(np.asarray, floor_bounds)
    gap = WALL_INSET - PILOT_RADIUS
    low = floor_low + (gap, 0, gap)
    high = floor_high - (gap, 0, gap)
    low[1], high[1] = floor_high[1] + 0.01, floor_high[1] + PILOT_HEIGHT
    for name in BOBS_OVEN.walls:
        node = room.interior.find_node(name)
        for index in node.meshes:
            primitive = room.interior.primitives[index]
            world = primitive.positions @ node.world_matrix[:3, :3].T + node.world_matrix[:3, 3]
            triangles = world if primitive.indices is None else world[primitive.indices]
            triangles = triangles.reshape(-1, 3, 3)
            if np.any(
                np.all((triangles.max(axis=1) >= low) & (triangles.min(axis=1) <= high), axis=1)
            ):
                raise ValueError(f"Review interior wall clearance for {name}")


def main():
    room = load_room(BOBS_OVEN)
    floor = room.floor
    # The approved shop uses an axis-aligned floor and perimeter walls.
    if not np.allclose(floor.matrix[:3, :3], np.diag(np.diag(floor.matrix[:3, :3]))):
        raise ValueError("Review navigation before projecting a rotated floor")
    floor_bounds = bounds(room.interior, BOBS_OVEN.floor)
    review_wall_clearance(room, floor_bounds)
    with asset_path(BOBS_OVEN.interior).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(
        json.dumps(
            {
                "version": 1,
                "asset_sha256": digest,
                "building": BOBS_OVEN.identity,
                "zone": "shop-floor",
                "floor": floor_bounds,
                "door": room.door.tolist(),
                "entry": room.entry.tolist(),
                "direction": room.direction.tolist(),
                "markers": {name: point.tolist() for name, point in room.markers.items()},
                "obstacles": {name: bounds(room.interior, name) for name in FURNITURE},
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
