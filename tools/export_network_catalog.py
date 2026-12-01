"""Project Arrival placement and bounds using client asset loaders. Run as a module."""

import json

from distributed.arrival_view import collision_fingerprint, projection, recovery_view
from distributed.catalog import (
    ARRIVAL,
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
    finally:
        game.world.terrain.dataset.close()
    data = {
        "source_sha256": fingerprint(critical(manifests())),
        "poses": poses,
        "collision_sha256": physics,
    }
    PROJECTION.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
