import tempfile
import unittest
from pathlib import Path

from distributed.catalog import COLLISION, load_catalog, load_collision
from distributed.collision import CollisionWorld, InvalidCollision
from distributed.protocol import ProtocolError
from distributed.world import PILOT_ASSET, Registry, initial_motion


def collision_fixture(proxies, *, heights=None):
    bounds = [0, 256, 0, 256]
    return CollisionWorld(
        dict(
            version=1,
            bounds=bounds,
            grid=32,
            heights=heights or [[0] * 9 for _ in range(9)],
            grading=[0, 0],
            floors=[],
            footprints=[[-10, -1, -10, -1]],
            proxies=proxies,
        )
    )


def obstacle(identity, lower, upper):
    return [identity, lower, upper, [0, 0, 0], False]


class CollisionAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.clock = lambda: self.now

    def test_thin_wall_at_partition_boundary_rejects_atomically(self):
        collision = collision_fixture([obstacle("thin", [127.98, 0, 120], [128.02, 3, 136])])
        registry = Registry(clock=self.clock, collision=collision, spawns=[[127.45, 0, 128]])
        pilot = registry.register("controller", PILOT_ASSET, 0)
        endpoint = [128.55, 0, 128]
        self.assertFalse(
            collision.swept(
                endpoint,
                endpoint,
                collision.candidates(endpoint, endpoint, registry.collision_state),
            )
        )
        old = registry.snapshot(), pilot.motion_budget, pilot.unsupported_ticks
        self.now = 0.3
        with self.assertRaisesRegex(InvalidCollision, "path crosses"):
            registry.update(
                "controller",
                pilot.identity,
                pilot.state
                | {
                    "sequence": 1,
                    "tick": 36,
                    "position": endpoint,
                },
                pilot.epoch,
                "active",
            )
        self.assertEqual((registry.snapshot(), pilot.motion_budget, pilot.unsupported_ticks), old)
        for session, epoch, code in (
            ("other", 1, "unauthorized"),
            ("controller", 0, "obsolete_epoch"),
        ):
            with self.assertRaises(ProtocolError) as failure:
                registry.update(
                    session, pilot.identity, pilot.state | {"sequence": 1}, epoch, "active"
                )
            self.assertEqual(failure.exception.code, code)

    def test_spawn_ground_and_wall_tangency(self):
        collision = collision_fixture([obstacle("wall", [20, 0, 20], [21, 3, 32])])
        with self.assertRaises(InvalidCollision):
            collision.validate_spawn([20.5, 0, 26], None)
        with self.assertRaises(InvalidCollision):
            collision.validate_spawn([18, 0.1, 26], None)
        self.assertTrue(collision.path_clear(([19.7, 0, 24], [19.7, 0, 26]), None))
        self.assertTrue(collision.path_clear(([19.7, 0, 24], [18.7, 0, 24]), None))
        self.assertFalse(collision.path_clear(([19.6, 0, 18], [20.6, 0, 21]), None))

    def test_unsupported_hover_and_terrain_penetration(self):
        collision = collision_fixture([obstacle("distant", [40, 0, 40], [41, 3, 41])])
        old = initial_motion([30, 0, 30], [0, 0, 0, 1])
        with self.assertRaisesRegex(InvalidCollision, "penetrates"):
            collision.validate(old, old | {"position": [30, -0.03, 30], "tick": 12}, 0.1, 0, None)
        edge = old | {"position": [254.6, 0, 30]}
        with self.assertRaisesRegex(InvalidCollision, "outside"):
            collision.validate(edge, edge | {"position": [254.8, 0, 30], "tick": 12}, 0.1, 0, None)
        airborne = old | {"position": [30, 0.2, 30], "linear_velocity": [0, 0.2, 0]}
        with self.assertRaisesRegex(InvalidCollision, "gravity"):
            collision.validate(airborne, airborne | {"tick": 6}, 0.05, 0, None)

    def test_steps_and_slopes(self):
        step = obstacle("step", [20, 0, 20], [22, 0.28, 23])
        world = collision_fixture([step])
        old = initial_motion([19.65, 0, 21], [0, 0, 0, 1])
        new = old | {"position": [20.2, 0.28, 21], "tick": 24}
        self.assertEqual(world.validate(old, new, 0.2, 0, None), (0, True))
        slope = collision_fixture([step], heights=[[48 * i for i in range(9)] for _ in range(9)])
        old = initial_motion([70, slope.floor([70, 0, 21]), 21], [0, 0, 0, 1])
        new = old | {"position": [70.3, slope.floor([70.3, 0, 21]), 21], "tick": 24}
        with self.assertRaisesRegex(InvalidCollision, "slope"):
            slope.validate(old, new, 0.2, 0, None)

    def test_curved_corner_witness_and_dense_partition(self):
        collision = collision_fixture([obstacle("wall", [20, 0, 20], [22, 3, 22])])
        old = initial_motion([19.56, 0, 20.38], [0, 0, 0, 1])
        old["linear_velocity"] = [0, 0, -6]
        new = old | {"position": [20.12, 0, 19.55], "tick": 36}
        self.assertFalse(collision.path_clear((old["position"], new["position"]), None))
        self.assertEqual(collision.validate(old, new, 0.3, 0, None), (0, True))
        dense = collision_fixture([obstacle(str(i), [12, 0, 13], [14, 2, 15]) for i in range(97)])
        with self.assertRaisesRegex(InvalidCollision, "candidate budget"):
            dense.candidates([14, 0, 15], [14.1, 0, 15], None)

    def test_authored_doors_and_wall(self):
        registry = Registry(clock=self.clock, spawns=[[254.4, 0, 4475]])
        pilot = registry.register("controller", PILOT_ASSET, 0)
        world = registry.collision
        self.assertFalse(
            world.path_clear(([254.4, 0, 4515], [255.6, 0, 4515]), registry.collision_state)
        )
        self.assertFalse(
            world.path_clear(([254.4, 0, 4495], [255.6, 0, 4495]), registry.collision_state)
        )
        candidate = pilot.state | {"sequence": 1, "tick": 36, "position": [255.6, 0, 4475]}
        self.now = 0.3
        with self.assertRaises(InvalidCollision):
            registry.update("controller", pilot.identity, candidate, 1, "active")
        registry.on_change("main_gate", {"progress": 1, "locked": False})
        registry.update("controller", pilot.identity, candidate, 1, "active")
        self.now = 0.6
        inside = candidate | {"sequence": 2, "tick": 72, "position": [255, 0, 4475]}
        registry.update("controller", pilot.identity, inside, 1, "active")
        with self.assertRaisesRegex(ProtocolError, "Obstacle would hit"):
            registry.on_change("main_gate", {"progress": 0, "locked": False})

    def test_contract_hash_and_missing_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "collision.json"
            with self.assertRaises(FileNotFoundError):
                load_catalog(collision_path=path)
            path.write_text(COLLISION.read_text().replace('"version":1', '"version":0'))
            with self.assertRaisesRegex(ValueError, "Incompatible"):
                load_catalog(collision_path=path)
        self.assertEqual(load_collision()["version"], 1)
