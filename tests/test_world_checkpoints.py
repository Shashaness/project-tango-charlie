"""Recovery state, checkpoint batching and real process-exit behavior."""

import asyncio
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from distributed.access import AccessStore, Denied
from distributed.catalog import PILOT_ASSET, yaw_quaternion
from distributed.checkpoints import Checkpoints
from distributed.connection import Connection
from distributed.object_recovery import placement_clear
from distributed.server import WorldServer
from distributed.tls import RuntimeTLS
from tools.run_jeep_walkthrough import launch_coordinator, provision, stop


class WorldCheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "identity.sqlite3"
        self.recovery = self.path.with_name("recovery.sqlite3")
        self.admin = AccessStore.initialize(self.path, "local")
        self.principal = str(uuid4())
        self.admin.provision(
            "pilot", "human", "player", "test", character="CHAR-000", principal=self.principal
        )
        self.credential = SimpleNamespace(
            principal=self.principal, fingerprint="a" * 64, issuer_fingerprint="b" * 64
        )
        self.admin.bind(self.principal, "a" * 64, "b" * 64, environment="local")
        self.character = self.admin.characters["CHAR-000"].id

    def open_world(self, *, initialize=False):
        access = AccessStore(self.path, "local", persistent=True, runtime_security=True)
        self.addCleanup(access.close)
        persistence = Checkpoints(
            access, self.recovery, initialize=initialize, location_seconds=1, metrics_seconds=1
        )
        world = WorldServer(
            "test",
            SimpleNamespace(environment="local"),
            access,
            recovery=True,
            checkpoints=persistence,
        )
        persistence.load(world)
        return world

    def publish_recovery_point(self, world, slot):
        registry = world.registry
        avatar = registry.register("peer", PILOT_ASSET, slot)
        registry.remember_location(self.character, avatar)
        saved = registry.recovery[self.character]
        registry.remove("peer")
        return saved

    def approve_jeep(self, world, distance=3):
        jeep = world.registry.objects["hangar-jeep"]
        jeep.state["position"][2] += distance
        world.request_parked_checkpoint(jeep)
        return jeep

    async def test_objects_and_pilots_share_generation_and_preserve_prior_while_ineligible(self):
        world = self.open_world(initialize=True)
        pilot = self.publish_recovery_point(world, 0)
        jeep = self.approve_jeep(world)
        saved = jeep.state["position"].copy()
        self.assertTrue(world.checkpoint_wake.is_set())
        self.assertEqual(world.checkpoints.transactions, 0)
        world.checkpoint()
        self.assertEqual((world.checkpoints.generation, world.checkpoints.written), (1, 2))
        self.assertFalse(world.checkpoints.dirty_objects)
        self.approve_jeep(world)
        for attribute, invalid in (
            ("occupancy", {"grant": "occupied"}),
            ("quarantined", True),
            ("group", "coupled"),
        ):
            original = getattr(jeep, attribute)
            setattr(jeep, attribute, invalid)
            self.assertFalse(world.checkpoints.mark_parked(world, jeep))
            world.checkpoints.flush(world, transition=True)
            self.assertEqual(world.checkpoints.generation, 1)
            setattr(jeep, attribute, original)
        jeep.state["linear_velocity"] = [0, 0, 3]
        world.checkpoints.flush(world, final=True)
        world.access.close()
        restarted = self.open_world()
        self.assertEqual(restarted.registry.objects["hangar-jeep"].state["position"], saved)
        self.assertEqual(restarted.registry.recovery[self.character], pilot)

    async def test_rejected_object_records_use_authored_fallback(self):
        world = self.open_world(initialize=True)
        jeep = self.approve_jeep(world)
        world.checkpoint()
        original = world.checkpoints.saved_objects["hangar-jeep"]
        # Find flat supported pavement where an authored proxy intersects the chassis.
        for x in range(70, 100):
            jeep.state["position"][0] = x
            if not placement_clear(world.registry, jeep, jeep.definition["stations"][0]):
                break
        else:
            self.fail("No obstructed fixture placement")
        obstructed = original | {"position": jeep.state["position"]}
        world.access.close()
        for row in (
            ("unknown", json.dumps(original)),
            ("parked_ground_vehicle", "{broken"),
            ("parked_ground_vehicle", json.dumps(obstructed)),
            ("parked_ground_vehicle", json.dumps(original | {"orientation": [0, 0, 0, 0]})),
        ):
            with self.subTest(row=row):
                with closing(sqlite3.connect(self.recovery)) as db, db:
                    db.execute("UPDATE objects SET policy = ?, placement = ?", row)
                with self.assertLogs("distributed.checkpoints", level="WARNING"):
                    restarted = self.open_world()
                restored = restarted.registry.objects["hangar-jeep"]
                self.assertEqual(restored.state["position"], restored.definition["position"])
                self.assertFalse(restored.quarantined)
                restarted.access.close()

    async def test_v1_migration_preserves_pilots_and_rolls_back_on_invalid_record(self):
        world = self.open_world(initialize=True)
        pilot = self.publish_recovery_point(world, 0)
        world.checkpoints.flush(world, transition=True)
        world.access.close()
        with closing(sqlite3.connect(self.recovery)) as db, db:
            db.execute("DROP TABLE objects")
            db.execute("PRAGMA user_version = 1")
            db.execute("INSERT INTO locations VALUES ('unknown', '[]')")
        with self.assertRaisesRegex(ValueError, "Unknown character"):
            self.open_world()
        with closing(sqlite3.connect(self.recovery)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertIsNone(
                db.execute("SELECT 1 FROM sqlite_master WHERE name = 'objects'").fetchone()
            )
            db.execute("DELETE FROM locations WHERE character = 'unknown'")
        migrated = self.open_world()
        self.assertEqual(migrated.registry.recovery[self.character], pilot)
        migrated.access.close()
        with closing(sqlite3.connect(self.recovery)) as db, db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
            db.execute("PRAGMA user_version = 99")
        with self.assertRaisesRegex(ValueError, "Unsupported recovery store"):
            self.open_world()

    async def test_periodic_batch_and_restart_with_fresh_grant_state(self):
        world = self.open_world(initialize=True)
        self.publish_recovery_point(world, 0)
        expected = self.publish_recovery_point(world, 1)
        with patch("distributed.checkpoints.time.monotonic", return_value=0):
            world.checkpoints.flush(world)
        self.assertEqual(world.checkpoints.generation, 0)
        with patch(
            "distributed.checkpoints.time.monotonic", return_value=world.checkpoints.next_location
        ):
            world.checkpoints.flush(world)
        self.assertEqual(world.checkpoints.generation, 1)
        self.assertEqual(world.checkpoints.written, 1)
        self.assertFalse(world.registry.dirty_recovery)
        world.checkpoints.flush(world, final=True)
        self.assertEqual(world.checkpoints.generation, 1)
        world.access.close()

        restarted = self.open_world()
        self.assertEqual(restarted.registry.recovery[self.character], expected)
        self.assertFalse(restarted.registry.avatars)
        self.assertFalse(restarted.registry.groups)
        self.assertNotEqual(world.instance, restarted.instance)
        avatar = restarted.registry.register("new", PILOT_ASSET, 0, character=self.character)
        self.assertEqual(avatar.state["position"], list(expected.position))
        self.assertEqual(avatar.state["linear_velocity"], [0, 0, 0])
        self.assertEqual(avatar.state["sequence"], 0)

    async def test_crash_discards_uncommitted_checkpoint_and_preserves_accounting(self):
        world = self.open_world(initialize=True)
        expected = self.publish_recovery_point(world, 0)
        jeep = self.approve_jeep(world).state["position"].copy()
        world.checkpoints.flush(world, final=True)
        self.publish_recovery_point(world, 1)
        world.access.close()
        child = """
import os
import sqlite3
import sys
from distributed.access import AccessStore

access = AccessStore(sys.argv[1], "local", persistent=True, runtime_security=True)
access.set_enabled(sys.argv[3], False)
db = sqlite3.connect(sys.argv[2])
db.execute("DELETE FROM locations")
db.execute("DELETE FROM objects")
db.execute("UPDATE metadata SET generation = 99")
os._exit(19)
"""
        result = subprocess.run(
            [sys.executable, "-c", child, str(self.path), str(self.recovery), self.principal],
            check=False,
        )
        self.assertEqual(result.returncode, 19)
        restarted = self.open_world()
        self.assertEqual(restarted.registry.recovery[self.character], expected)
        self.assertEqual(restarted.checkpoints.generation, 1)
        self.assertEqual(restarted.registry.objects["hangar-jeep"].state["position"], jeep)
        self.assertEqual(self.admin.events()[-1]["reason"], "suspended")
        with self.assertRaisesRegex(Denied, "principal_suspended"):
            restarted.access.authorize_world(self.credential, "test")

    async def test_real_coordinator_kill_and_orderly_restart(self):
        async def wait_for(check):
            async with asyncio.timeout(5):
                while not (result := check()):
                    await asyncio.sleep(0.02)
                return result

        def client(stack, port, folder):
            connection = Connection(
                "127.0.0.1",
                port,
                5,
                tls=RuntimeTLS.load(private / folder / "tls.json", server=False),
            )
            stack.callback(connection.close)
            connection.open()
            return connection

        async def station(connection):
            self.assertTrue(connection.request_station("hangar-jeep", "driver"))
            result = await wait_for(connection.take_station_outcome)
            self.assertTrue(result["accepted"], result)

        async def publish(connection, *, moving, shift):
            jeep = connection.snapshot()["hangar-jeep"]
            state = jeep["state"]
            x, y, z = state["position"]
            latest = state | {
                "sequence": state["sequence"] + 1,
                "tick": state["tick"] + 6,
                "position": [x, y, z + shift],
                "parking_brake": not moving,
                "linear_velocity": [0, 0, 2 if moving else 0],
            }
            self.assertTrue(connection.publish_vehicle(latest, jeep["occupancy"]["grant"]))
            row = await wait_for(
                lambda: (
                    connection.snapshot()["hangar-jeep"]
                    if connection.snapshot()["hangar-jeep"]["state"] == latest
                    else None
                )
            )
            return row["state"]

        def committed():
            with closing(sqlite3.connect(store, timeout=1)) as db:
                return db.execute("SELECT placement, generation FROM objects").fetchone()

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            private = Path(folder)
            provision(private, ("CHAR-000", "NPC-001"))
            store = private / "recovery.sqlite3"
            options = ("--checkpoint-store", store)
            coordinator, port = launch_coordinator(
                stack, private / "first.log", private, *options, "--initialize-checkpoint-store"
            )
            driver = client(stack, port, "client")
            await station(driver)
            parked = await publish(driver, moving=False, shift=1.2)
            self.assertIsNone(committed())  # No SQL record while occupied, even with brake set.
            await station(driver)
            row = await wait_for(committed)
            self.assertEqual(json.loads(row[0])["position"], parked["position"])
            self.assertEqual(row[1], 1)
            await station(driver)
            moving = await publish(driver, moving=True, shift=3)
            self.assertNotEqual(moving["position"], parked["position"])
            self.assertEqual(committed(), row)
            coordinator.kill()
            self.assertEqual(coordinator.wait(timeout=5), -9)
            driver.close()

            coordinator, port = launch_coordinator(stack, private / "second.log", private, *options)
            second = client(stack, port, "client")
            observer = client(stack, port, "client-2")
            recovered = second.snapshot()["hangar-jeep"]
            self.assertEqual(recovered, observer.snapshot()["hangar-jeep"])
            self.assertNotEqual(second.instance, driver.instance)
            self.assertEqual(recovered["state"]["position"], parked["position"])
            print(
                f"Coordinator SIGKILL returned -9. Restored generation {row[1]}, "
                f"parked={parked['position']}, discarded moving={moving['position']}"
            )
            self.assertIsNone(recovered["authority"])
            self.assertNotIn("occupancy", recovered)
            self.assertEqual(recovered["epoch"], 0)
            self.assertEqual(recovered["state"]["linear_velocity"], [0, 0, 0])
            await station(second)
            await publish(second, moving=False, shift=0.5)
            await station(second)
            committed_after_exit = await wait_for(
                lambda: committed() if committed() != row else None
            )
            stop(coordinator)
            self.assertEqual(coordinator.returncode, 0)
            _, port = launch_coordinator(stack, private / "third.log", private, *options)
            third = client(stack, port, "client")
            self.assertNotEqual(third.instance, second.instance)
            self.assertEqual(
                third.snapshot()["hangar-jeep"]["state"]["position"],
                json.loads(committed_after_exit[0])["position"],
            )

    async def test_failed_batch_retains_pending_state_without_hiding_missing_store(self):
        world = self.open_world(initialize=True)
        self.publish_recovery_point(world, 0)
        with closing(sqlite3.connect(self.recovery)) as blocker:
            blocker.execute("BEGIN EXCLUSIVE")
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                world.checkpoints.flush(world, transition=True)
            blocker.rollback()
        self.assertEqual(world.registry.dirty_recovery, {self.character})
        self.assertEqual(world.checkpoints.generation, 0)
        world.checkpoints.flush(world, transition=True)
        self.assertEqual(world.checkpoints.generation, 1)
        world.access.close()
        self.recovery.unlink()
        with self.assertRaisesRegex(sqlite3.OperationalError, "file unavailable"):
            self.open_world()

    async def test_conflicting_generation_rolls_back_whole_batch(self):
        first = self.open_world(initialize=True)
        second = self.open_world()
        expected = self.publish_recovery_point(first, 0)
        self.publish_recovery_point(second, 1)
        first_jeep = self.approve_jeep(first)
        first_jeep.state["orientation"] = yaw_quaternion(25)
        self.approve_jeep(second, distance=4)
        first.checkpoints.flush(first, final=True)
        with self.assertRaisesRegex(sqlite3.OperationalError, "generation changed"):
            second.checkpoints.flush(second, transition=True)
        self.assertEqual(second.registry.dirty_recovery, {self.character})
        first.access.close()
        second.access.close()
        restarted = self.open_world()
        self.assertEqual(restarted.registry.recovery[self.character], expected)
        self.assertEqual(restarted.checkpoints.generation, 1)
        jeep = restarted.registry.objects["hangar-jeep"]
        self.assertEqual(jeep.state["position"], first_jeep.state["position"])
        for actual, wanted in zip(jeep.state["orientation"], first_jeep.state["orientation"]):
            self.assertAlmostEqual(actual, wanted)

    async def test_historical_metrics_keep_recent_deltas_without_accounting_writes(self):
        world = self.open_world(initialize=True)
        prior = self.admin.events()
        with patch("distributed.checkpoints.HISTORY_ROWS", 2):
            for count in (1, 4, 9, 16):
                world.received = count
                world.checkpoints.flush(world, final=True)
        with closing(sqlite3.connect(self.recovery)) as db:
            rows = db.execute("SELECT sample FROM metrics ORDER BY id").fetchall()
        self.assertEqual([json.loads(row[0])["messages_in"] for row in rows], [5, 7])
        self.assertEqual(world.checkpoints.generation, 0)
        self.assertEqual(self.admin.events(), prior)

    async def test_incompatible_store_scope_fails_on_startup(self):
        world = self.open_world(initialize=True)
        world.access.close()
        with closing(sqlite3.connect(self.recovery)) as db, db:
            db.execute("UPDATE metadata SET scope = 'different-world'").close()
        with self.assertRaisesRegex(ValueError, "Invalid recovery scope"):
            self.open_world()
