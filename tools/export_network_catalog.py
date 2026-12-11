"""Project Arrival placement and bounds using client asset loaders. Run as a module."""

import json

from distributed.arrival_view import (
    collision_fingerprint,
    collision_projection,
    pilot_spawns,
    projection,
    recovery_view,
    station_projection,
)
from distributed.catalog import (
    ARRIVAL,
    COLLISION,
    PROJECTION,
    critical,
    fingerprint,
    manifests,
)
from engine.game import Game
from game.world_manifest import load_manifest


def main():
    definition = load_manifest(ARRIVAL / "world.json")
    game = Game(world_manifest=definition, enemy_count=0)
    try:
        scene = recovery_view(game)
        poses = projection(game, scene)
        physics = collision_fingerprint(game, scene)
        collision = collision_projection(game, scene)
        spawns = pilot_spawns(game, poses["trolley"]["position"])
        stations = station_projection(game)
    finally:
        game.world.terrain.dataset.close()
    data = {
        "source_sha256": fingerprint(critical(manifests())),
        "poses": poses,
        "pilot_spawns": spawns,
        "stations": stations,
        "collision_sha256": physics,
        "headless_collision_sha256": fingerprint(collision),
    }
    COLLISION.write_text(json.dumps(collision, separators=(",", ":")) + "\n", encoding="utf-8")
    PROJECTION.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
