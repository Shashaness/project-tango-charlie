"""Recovery state, checkpoint batching and real process-exit behavior."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from distributed.access import AccessStore, Denied
from distributed.catalog import PILOT_ASSET
from distributed.checkpoints import Checkpoints
from distributed.server import WorldServer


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
        self.assertEqual(self.admin.events()[-1]["reason"], "suspended")
        with self.assertRaisesRegex(Denied, "principal_suspended"):
            restarted.access.authorize_world(self.credential, "test")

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
        first.checkpoints.flush(first, transition=True)
        with self.assertRaisesRegex(sqlite3.OperationalError, "generation changed"):
            second.checkpoints.flush(second, transition=True)
        self.assertEqual(second.registry.dirty_recovery, {self.character})
        first.access.close()
        second.access.close()
        restarted = self.open_world()
        self.assertEqual(restarted.registry.recovery[self.character], expected)
        self.assertEqual(restarted.checkpoints.generation, 1)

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
