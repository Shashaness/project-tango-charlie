"""Client-side view of the existing Arrival recovery scene."""

import numpy as np

from game.equipment import RecoveryScene

from .catalog import ARRIVAL, PROJECTION, fingerprint, read, yaw_quaternion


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
    poses["trolley"]["orientation"] = rounded(
        yaw_quaternion(np.degrees(scene.towable.heading)), 9
    )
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


def verify_local_projection(game, scene):
    exported = read(PROJECTION)
    if (
        projection(game, scene) != exported["poses"]
        or collision_fingerprint(game, scene) != exported["collision_sha256"]
    ):
        raise ValueError("Incompatible local Arrival collision or placement projection.")
