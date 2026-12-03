"""Measure headless collision queries and run the native Pilot against Arrival geometry."""

import argparse
import json
import math
import statistics
import tracemalloc
from time import perf_counter_ns

from distributed.catalog import load_collision
from distributed.collision import CollisionWorld
from distributed.validation import InvalidMotion
from distributed.world import PILOT_ASSET, Registry
from game.pilot_limits import PILOT_TICK_HZ
from game.player_control import Pilot


def measure(iterations):
    start = perf_counter_ns()
    data = load_collision()
    loaded = perf_counter_ns()
    world = CollisionWorld(data)
    indexed = perf_counter_ns()
    tracemalloc.start()
    measured = CollisionWorld(load_collision())
    retained, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    registry = Registry(collision=world)
    points = (
        ([395.23, 0, 4476.25], [395.23, 0, 4476.45]),
        ([254.4, 0, 4475], [255.6, 0, 4475]),
        ([254.4, 0, 4495], [254.4, 0, 4495.3]),
        ([19.0, 0, 4850], [19.4, 0, 4850.3]),
    )
    candidates, timings = [], []
    for n in range(iterations):
        a, b = points[n % len(points)]
        boxes = world.candidates(a, b, registry.collision_state)
        candidates.append(len(boxes))
        start_query = perf_counter_ns()
        world.swept(a, b, boxes)
        timings.append((perf_counter_ns() - start_query) / 1000)
    timings.sort()
    return {
        "load_verify_ms": (loaded - start) / 1_000_000,
        "index_ms": (indexed - loaded) / 1_000_000,
        "collision_retained_bytes": retained,
        "collision_init_peak_bytes": peak,
        "proxy_count": len(measured.proxies),
        "cell_count": len(measured.cells),
        "densest_cell": max(map(len, measured.cells.values())),
        "candidates_mean": statistics.mean(candidates),
        "candidates_max": max(candidates),
        "sweep_p50_us": timings[len(timings) // 2],
        "sweep_p95_us": timings[int(len(timings) * 0.95)],
    }


def authored_controller():
    import numpy as np

    from distributed.arrival_view import recovery_view, verify_local_projection
    from distributed.catalog import ARRIVAL
    from engine.game import Game
    from game.world_manifest import load_manifest

    game = Game(world_manifest=load_manifest(ARRIVAL / "world.json"), enemy_count=0)
    try:
        scene = recovery_view(game)
        verify_local_projection(game, scene)
        space = game.player_control.space
        space.interactive_obstacles = scene.named_obstacles
        routes = (
            ("walk-run-turn-jump", (395.228958, 4476.249565), 0, None),
            ("closed-gate-approach", (253, 4475), math.pi / 2, None),
            ("open-gate", (253, 4475), math.pi / 2, "main_gate"),
            ("narrow-personnel-door", (253, 4515), math.pi / 2, "personnel_door"),
            ("wall-parallel-and-away", (254.42, 4494), 0.12, None),
            ("authored-curb", (111.9, 4755.35), math.pi / 2, None),
            ("authored-slope", (640, 5400), math.pi / 2, None),
        )
        results = []
        for route, (x, z), heading, opened in routes:
            now = 0.0
            position = [x, space.terrain(np.array([x, 0, z])), z]
            registry = Registry(clock=lambda: now, spawns=[position])
            if opened:
                registry.on_change(opened, {"progress": 1, "locked": False})
                scene.objects[opened].progress = 1
                scene.objects[opened].locked = False
                scene.revision += 1
            obj = registry.register("pilot", PILOT_ASSET, 0)
            obj.state["orientation"] = [0, math.sin(heading / 2), 0, math.cos(heading / 2)]
            pilot = Pilot(position, (math.sin(heading), 0, math.cos(heading)))
            errors = {}
            timings = []
            peak_y = pilot.position[1]
            for tick in range(1, 241):
                now = tick / PILOT_TICK_HZ
                steer = int(
                    (route == "walk-run-turn-jump" and 110 <= tick < 180)
                    or (route == "wall-parallel-and-away" and 120 <= tick < 152)
                )
                pilot.update(
                    1 / PILOT_TICK_HZ,
                    space,
                    1,
                    route == "walk-run-turn-jump" and tick > 60,
                    route == "walk-run-turn-jump" and tick == 96,
                    steer=steer,
                )
                peak_y = max(peak_y, pilot.position[1])
                if tick % 6:
                    continue
                yaw = pilot.heading
                proposal = dict(
                    sequence=tick // 6,
                    tick=tick,
                    position=pilot.position.tolist(),
                    orientation=[0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
                    linear_velocity=pilot.velocity.tolist(),
                    angular_velocity=[0, -math.tau / 3 * steer, 0],
                    clip=pilot.clip,
                )
                start = perf_counter_ns()
                try:
                    registry.update("pilot", obj.identity, proposal, obj.epoch, "active")
                except InvalidMotion as error:
                    errors[str(error)] = errors.get(str(error), 0) + 1
                timings.append((perf_counter_ns() - start) / 1000)
            results.append(
                dict(
                    route=route,
                    accepted=40 - sum(errors.values()),
                    rejected=errors,
                    start=position,
                    end=pilot.position.tolist(),
                    peak_y=float(peak_y),
                    registry_mean_us=round(statistics.mean(timings), 2),
                )
            )
            if opened:
                scene.objects[opened].progress = 0
                scene.objects[opened].locked = opened == "personnel_door"
                scene.revision += 1
        return results
    finally:
        game.world.terrain.dataset.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, choices=range(100, 10001), default=2000)
    parser.add_argument("--authored-controller", action="store_true")
    args = parser.parse_args()
    print(json.dumps(measure(args.iterations)))
    if args.authored_controller:
        for result in authored_controller():
            print(json.dumps(result))


if __name__ == "__main__":
    main()
