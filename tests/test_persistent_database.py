"""Coordinator SQLite handle ownership, isolation and failure paths."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from distributed.access import AccessStore, Denied
from distributed.tls import RuntimeTLS
from tools.ptc_local_tls import provision


class PersistentDatabaseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.path = self.directory / "identity.sqlite3"
        self.admin = AccessStore.initialize(self.path, "local")
        self.principal = str(uuid4())
        self.credential = SimpleNamespace(
            principal=self.principal, fingerprint="a" * 64, issuer_fingerprint="b" * 64
        )
        self.admin.provision("pilot", "human", "player", "test", principal=self.principal)
        self.admin.bind(self.principal, "a" * 64, "b" * 64, environment="local")
        self.store = AccessStore(self.path, "local", persistent=True)
        self.addCleanup(self.store.close)

    def test_reuse_read_visibility_and_owned_shutdown(self):
        with self.store.database_scope() as db:
            original = db
        with patch.object(self.store, "connect", side_effect=AssertionError("Unexpected open")):
            self.assertEqual(self.store.authorize_world(self.credential, "test"), "player")
            self.admin.set_enabled(self.principal, False)
            with self.assertRaisesRegex(Denied, "principal_suspended"):
                self.store.authorize_world(self.credential, "test")
            self.admin.set_enabled(self.principal, True)
            self.assertEqual(self.store.authorize_world(self.credential, "test"), "player")
            with self.store.database_scope() as db:
                self.assertIs(db, original)
                self.assertFalse(db.in_transaction)
        with ThreadPoolExecutor(max_workers=1) as executor:
            with self.assertRaisesRegex(sqlite3.ProgrammingError, "owner thread"):
                executor.submit(self.store.events).result()
        self.store.close()
        self.store.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            original.execute("SELECT 1")
        with self.assertRaisesRegex(sqlite3.OperationalError, "unavailable"):
            self.store.events()

    def test_rollback_on_accounting_failure_and_lock(self):
        before = self.admin.events()
        with patch.object(self.store, "write_event", side_effect=sqlite3.OperationalError("quota")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "quota"):
                self.store.set_enabled(self.principal, False)
        self.assertEqual(self.store.authorize_world(self.credential, "test"), "player")
        self.assertEqual(self.admin.events(), before)
        with closing(self.admin.connect()) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                self.store.event("test_write", "allowed", "locked")
            blocker.rollback()
        self.assertEqual(self.admin.events(), before)
        self.store.event("test_write", "allowed", "committed")
        self.assertEqual(len(self.admin.events()), len(before) + 1)

    def test_unavailable_file_fences_the_existing_handle(self):
        original = self.path.with_name("identity-original.sqlite3")
        self.path.rename(original)
        with self.assertRaisesRegex(sqlite3.OperationalError, "file unavailable"):
            self.store.authorize_world(self.credential, "test")
        original.rename(self.path)
        with self.assertRaisesRegex(sqlite3.OperationalError, "connection unavailable"):
            self.store.events()

    def test_replaced_file_does_not_read_stale_authority(self):
        self.path.rename(self.path.with_name("identity-old.sqlite3"))
        AccessStore.initialize(self.path, "local")
        with self.assertRaisesRegex(sqlite3.OperationalError, "file was replaced"):
            self.store.authorize_world(self.credential, "test")

    def test_startup_validation_failure_closes_connection(self):
        handle = self.admin.connect()
        with patch.object(AccessStore, "connect", return_value=handle):
            with self.assertRaisesRegex(Denied, "environment_mismatch"):
                AccessStore(self.path, "development", persistent=True)
        with self.assertRaises(sqlite3.ProgrammingError):
            handle.execute("SELECT 1")

    def test_server_crl_checkpoint_reuses_and_closes_connection(self):
        credentials = self.directory / "credentials"
        credentials.mkdir(mode=0o700)
        provision(credentials)
        lifecycle = RuntimeTLS.load(
            credentials / "server/tls.json", server=True, persistent=True
        ).lifecycle
        self.addCleanup(lifecycle.close)
        with lifecycle.database_scope() as handle:
            self.assertFalse(handle.in_transaction)
        with patch.object(lifecycle, "connect", side_effect=AssertionError("Unexpected open")):
            lifecycle.next_poll = 0
            lifecycle.check()
            with lifecycle.database_scope() as db:
                self.assertIs(db, handle)
                self.assertFalse(db.in_transaction)
        lifecycle.close()
        with self.assertRaises(sqlite3.ProgrammingError):
            handle.execute("SELECT 1")

    def test_runtime_context_observes_external_and_local_authority_changes(self):
        store = AccessStore(self.path, "local", persistent=True, runtime_security=True)
        self.addCleanup(store.close)
        self.admin.assign(self.principal, "CHAR-000")
        character = store.authorize_character(self.credential, "test")
        self.assertEqual(store.authorize_character(self.credential, "test"), character)
        self.assertEqual(store.cached_binding.cache_info().hits, 1)
        self.admin.remove(self.principal)
        with self.assertRaisesRegex(Denied, "character_unassigned"):
            store.authorize_character(self.credential, "test")
        store.set_enabled(self.principal, False)
        with self.assertRaisesRegex(Denied, "principal_suspended"):
            store.authorize_world(self.credential, "test")
        self.admin.set_enabled(self.principal, True)
        self.admin.change_credential(self.credential.fingerprint, "suspended")
        with self.assertRaisesRegex(Denied, "credential_suspended"):
            store.authorize_world(self.credential, "test")

    def test_runtime_context_grant_invalidation_and_database_errors(self):
        store = AccessStore(self.path, "local", persistent=True, runtime_security=True)
        self.addCleanup(store.close)
        grant = str(uuid4())
        store.grant_valid(grant)
        self.admin.event("simulation_grant_created", "allowed", "test", grant=grant)
        self.admin.revoke_grant(grant)
        with self.assertRaisesRegex(Denied, "simulation_grant_revoked"):
            store.grant_valid(grant)
        store.authorize_world(self.credential, "test")
        with closing(self.admin.connect()) as blocker:
            blocker.execute("BEGIN EXCLUSIVE")
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                store.authorize_world(self.credential, "test")
            blocker.rollback()
        self.path.rename(self.path.with_suffix(".old"))
        with self.assertRaisesRegex(sqlite3.OperationalError, "file unavailable"):
            store.authorize_world(self.credential, "test")
