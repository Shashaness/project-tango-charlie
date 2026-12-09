"""Persistent identity, character authorization, and accounting regressions."""

import secrets
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from distributed.access import CANON, AccessStore, Denied
from distributed.characters import load_characters
from distributed.tls import Credential
from tools import pki_store, ptc_identity

WORLD = "tango_charlie"
ISSUER = "b" * 64


class IdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "identity.sqlite3"
        self.store = AccessStore.initialize(self.path, "development")

    def credential(self, fingerprint, principal, issuer=ISSUER):
        return Credential(fingerprint, "test issuer", issuer, principal)

    def test_canon_and_repeatable_bootstrap(self):
        canon = load_characters()
        self.assertEqual(len(canon), 8)
        self.assertEqual(set(canon), {value[2] for value in CANON.values()} | {"NPC-007"})
        self.assertEqual(len({character.id for character in canon.values()}), 8)
        self.assertEqual(canon["CHAR-000"].assigned_aircraft, "TC167")
        principals = self.store.bootstrap(WORLD)
        self.assertEqual(len(set(principals.values())), 7)
        self.assertFalse(set(principals.values()) & {character.id for character in canon.values()})
        events = self.store.events()
        restarted = AccessStore(self.path, "development")
        self.assertEqual(restarted.bootstrap(WORLD), principals)
        self.assertEqual(restarted.events(), events)
        self.assertEqual(sum(row["event"] == "character_control_assigned" for row in events), 7)
        for i, (alias, (_, role, code)) in enumerate(CANON.items()):
            with self.subTest(alias=alias):
                principal = principals[alias]
                fp = f"{i:064x}"
                self.store.bind(principal, fp, ISSUER, environment="development")
                credential = self.credential(fp, principal)
                self.assertEqual(self.store.authorize_world(credential, WORLD), role)
                self.assertEqual(self.store.authorize_character(credential, WORLD), canon[code].id)
                unrelated = canon["NPC-006" if code != "NPC-006" else "NPC-001"].id
                with self.assertRaisesRegex(Denied, "character_access_denied"):
                    self.store.authorize_character(credential, WORLD, unrelated)

    def test_explicit_binding_and_assignment_survive_reopen_and_rotation(self):
        shawn = self.store.provision("shawn", "human", "player", WORLD)
        old = self.credential("1" * 64, shawn)
        with self.assertRaisesRegex(Denied, "credential_not_bound"):
            self.store.authorize_world(old, WORLD)
        self.store.bind(shawn, old.fingerprint, ISSUER, environment="development")
        with self.assertRaisesRegex(Denied, "character_unassigned"):
            self.store.authorize_character(old, WORLD)
        self.store.assign(shawn, "CHAR-000")
        kara = self.store.characters["CHAR-000"]
        self.assertEqual(self.store.authorize_character(old, WORLD), kara.id)
        restarted = AccessStore(self.path, "development")
        rotated = self.credential("2" * 64, shawn)
        restarted.bind(shawn, rotated.fingerprint, ISSUER, environment="development")
        self.assertEqual(restarted.authorize_character(rotated, WORLD), kara.id)
        self.store.set_enabled(shawn, False)
        with self.assertRaisesRegex(Denied, "principal_suspended"):
            restarted.authorize_character(rotated, WORLD)
        self.store.remove(shawn)
        self.assertEqual(load_characters()["CHAR-000"], kara)
        self.store.set_enabled(shawn, True)
        with self.assertRaisesRegex(Denied, "character_unassigned"):
            restarted.authorize_character(rotated, WORLD)
        events = [
            row for row in self.store.events() if row["event"].startswith("character_control")
        ]
        self.assertEqual(
            [row["event"] for row in events],
            ["character_control_assigned", "character_control_removed"],
        )
        for row in events:
            self.assertEqual((row["principal"], row["character"]), (shawn, kara.id))
            self.assertTrue(row["actor"].startswith("os-uid:"))
            self.assertTrue(row["timestamp"].endswith("+00:00"))
            self.assertIsNone(row["grant"])

    def test_administration_bootstrap_and_bind_verified_leaf(self):
        root = self.path.parent
        parser = ptc_identity.parser()
        common = [str(self.path), "development"]
        principals = ptc_identity.run(parser.parse_args([*common, "bootstrap"]))
        shawn = principals["shawn"]
        passwords = [secrets.token_urlsafe(24).encode() for _ in range(4)]
        trust = pki_store.Store.initialize(root / "trust", "development")
        trust.create_authority("root", root / "offline", passwords[0])
        trust.create_authority(
            "client-ca",
            root / "issuer",
            passwords[1],
            root / "offline" / "private.key",
            passwords[0],
        )
        certificate = trust.issue(
            "client",
            root / "player",
            root / "issuer" / "private.key",
            passwords[1],
            approved=True,
            principal_id=shawn,
            identity_class="human",
            key_password=passwords[2],
            package_password=passwords[3],
        )
        path = root / "player" / "certificate.pem"
        result = ptc_identity.run(parser.parse_args([*common, "bind", str(trust.path), str(path)]))
        self.assertEqual(
            result, {"principal": shawn, "fingerprint": pki_store.fingerprint(certificate)}
        )
        issuer = pki_store.fingerprint(trust.authority("client-ca"))
        credential = self.credential(result["fingerprint"], shawn, issuer)
        self.assertEqual(
            self.store.authorize_character(credential, WORLD), self.store.characters["CHAR-000"].id
        )

    def test_world_roles_and_production_require_separate_approval(self):
        observer = self.store.provision("catalog-reader", "service", "observer", WORLD)
        credential = self.credential("1" * 64, observer)
        self.store.bind(observer, credential.fingerprint, ISSUER, environment="development")
        self.assertEqual(self.store.authorize_world(credential, WORLD), "observer")
        with self.assertRaisesRegex(Denied, "character_role_denied"):
            self.store.authorize_character(credential, WORLD)
        with self.assertRaisesRegex(Denied, "world_access_denied"):
            self.store.authorize_world(credential, "other")
        with self.assertRaisesRegex(Denied, "unknown_principal"):
            self.store.authorize_world(self.credential("0" * 64, str(uuid4())), WORLD)
        with self.assertRaisesRegex(Denied, "identity_environment_mismatch"):
            AccessStore(self.path, "production")
        path = self.path.with_name("production-test.sqlite3")
        with self.assertRaisesRegex(Denied, "production_approval_required"):
            AccessStore.initialize(path, "production")
        production = AccessStore.initialize(path, "production", approve_production=True)
        with self.assertRaisesRegex(Denied, "development_bootstrap_only"):
            production.bootstrap(WORLD)
        with self.assertRaisesRegex(Denied, "production_approval_required"):
            AccessStore(path, "production").provision("shawn", "human", "player", WORLD)
        with self.assertRaisesRegex(Denied, "credential_environment_mismatch"):
            production.bind(observer, credential.fingerprint, ISSUER, environment="development")
        with self.assertRaisesRegex(Denied, "unknown_principal"):
            production.authorize_world(credential, WORLD)
