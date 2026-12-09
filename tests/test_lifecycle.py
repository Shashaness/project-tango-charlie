"""Disposable certificate lifecycle and active authorization enforcement tests."""

import asyncio
import secrets
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from cryptography import x509
from test_mutual_tls import HELLO, Domain

from distributed.access import AccessStore, Denied
from distributed.connection import Connection
from distributed.protocol import encode, message, read_frame
from distributed.revocation import LifecycleError, RevocationState, utcnow
from distributed.server import WorldServer, listen
from distributed.tls import Credential, RuntimeTLS
from tools import pki_lifecycle as administration
from tools import pki_profiles as profiles
from tools import pki_store as pki
from tools import ptc_identity
from tools.pki_lifecycle import build_crl


def replacement(path, data):
    staging = path.with_suffix(".pending")
    staging.write_bytes(data)
    staging.replace(path)


class CRLTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.domain = Domain(self.folder, "development")
        self.key, self.issuer = self.domain.issuers["client"]
        self.source = self.folder / "crl.pem"
        self.checkpoint = self.folder / "checkpoint.sqlite3"

    def state(self):
        return RevocationState(self.source, self.checkpoint, self.issuer, "development", 1)

    def publish(self, number, seconds=20, entries=(), key=None):
        crl = build_crl(self.issuer, key or self.key, number, entries, seconds=seconds)
        replacement(self.source, crl.public_bytes(pki.PEM))
        return crl

    def test_missing_wrong_issuer_and_bad_signature(self):
        with self.assertRaisesRegex(LifecycleError, "missing_or_malformed"):
            self.state()
        wrong_key, wrong_issuer = self.domain.issuers["server"]
        self.source.write_bytes(build_crl(wrong_issuer, wrong_key, 1).public_bytes(pki.PEM))
        with self.assertRaisesRegex(LifecycleError, "invalid_crl_issuer_or_signature"):
            self.state()
        self.publish(1, key=wrong_key)
        with self.assertRaisesRegex(LifecycleError, "invalid_crl_issuer_or_signature"):
            self.state()

    def test_rollback_persistence_and_bounded_fallback(self):
        old = self.publish(1)
        self.state()
        when = utcnow().replace(microsecond=0)
        new = self.publish(2, entries=[(15, when, x509.ReasonFlags.key_compromise)])
        self.state()
        replacement(self.source, old.public_bytes(pki.PEM))
        restarted = self.state()
        self.assertEqual(restarted.current[0], 2)
        self.assertEqual(restarted.error, "crl_rollback")
        self.publish(3)  # A complete list must preserve permanent revocations.
        self.assertEqual(self.state().error, "crl_drops_permanent_revocations")
        replacement(self.source, b"invalid")
        self.assertEqual(self.state().current[0], 2)
        with (
            patch("distributed.revocation.utcnow", return_value=new.next_update_utc),
            self.assertRaisesRegex(LifecycleError, "crl_stale"),
        ):
            self.state()
        with (
            patch("distributed.revocation.utcnow", return_value=when - timedelta(seconds=2)),
            self.assertRaisesRegex(LifecycleError, "trusted_clock_rollback"),
        ):
            self.state()

    def test_issuer_transition_keeps_checkpoint_namespaces_separate(self):
        self.publish(9)
        self.state()
        new_key, new_issuer = self.domain.issuer("client")
        replacement(self.source, build_crl(new_issuer, new_key, 1).public_bytes(pki.PEM))
        self.assertEqual(self.state().current[0], 9)
        with self.assertRaises(LifecycleError):
            RevocationState(
                self.source, self.folder / "unapproved.sqlite3", self.issuer, "development"
            )
        approved = RevocationState(self.source, self.checkpoint, new_issuer, "development")
        self.assertEqual(approved.current[0], 1)

    def test_renew_retire_publish_and_expiration_inventory(self):
        trust = pki.Store.initialize(self.folder / "trust", "development")
        password = secrets.token_urlsafe(24).encode()
        root = self.folder / "root"
        trust.create_authority("root", root, password)
        principal = str(uuid4())
        revoked = None
        for role in ("client", "server"):
            with self.subTest(role=role):
                issuer = self.folder / role
                trust.create_authority(
                    f"{role}-ca", issuer, password, root / "private.key", password
                )
                options = (
                    {"endpoints": ("localhost",)}
                    if role == "server"
                    else {
                        "principal_id": principal,
                        "identity_class": "human",
                        "package_password": password,
                    }
                )
                old = trust.issue(
                    role,
                    self.folder / f"old-{role}",
                    issuer / "private.key",
                    password,
                    approved=True,
                    days=2,
                    key_password=password,
                    **options,
                )
                new = administration.renew(
                    trust,
                    old,
                    role,
                    self.folder / f"new-{role}",
                    issuer / "private.key",
                    password,
                    key_password=password,
                    package_password=password,
                    days=3,
                )
                self.assertNotEqual(old.public_key(), new.public_key())
                self.assertEqual(
                    old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                    new.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                )
                administration.revoke(
                    trust, old, role, x509.ReasonFlags.cessation_of_operation, retired=True
                )
                with self.assertRaisesRegex(ValueError, "separate approved enrollment"):
                    administration.renew(
                        trust,
                        old,
                        role,
                        self.folder / "refused",
                        issuer / "private.key",
                        password,
                        key_password=password,
                    )
                for number in (1, 2):
                    result = administration.publish(
                        trust,
                        role,
                        issuer / "private.key",
                        password,
                        self.folder / f"{role}-crl.pem",
                        60,
                    )
                    self.assertEqual(result["number"], number)
                    self.assertEqual(result["entries"][0]["serial"], format(old.serial_number, "x"))
                revoked = old
        self.assertIsNotNone(revoked)
        self.assertEqual(len(administration.upcoming(trust, 4)), 4)

    def test_approved_overlap_deadline_retires_old_leaf_at_publication(self):
        trust = pki.Store.initialize(self.folder / "rotation", "development")
        password = secrets.token_urlsafe(24).encode()
        root, issuer = self.folder / "root", self.folder / "issuer"
        trust.create_authority("root", root, password)
        trust.create_authority("server-ca", issuer, password, root / "private.key", password)
        key = issuer / "private.key"
        old = trust.issue(
            "server",
            self.folder / "old",
            key,
            password,
            approved=True,
            endpoints=("localhost",),
            key_password=password,
        )
        start = profiles.now()
        with patch.object(profiles, "now", return_value=start):
            administration.renew(
                trust,
                old,
                "server",
                self.folder / "new",
                key,
                password,
                key_password=password,
                overlap_seconds=3,
            )
            early = administration.publish(trust, "server", key, password, self.source, 60)
        self.assertEqual(early["entries"], [])
        with patch.object(profiles, "now", return_value=start + timedelta(seconds=3)):
            final = administration.publish(trust, "server", key, password, self.source, 60)
        self.assertEqual(final["entries"][0]["serial"], format(old.serial_number, "x"))
        self.assertEqual(final["entries"][0]["reason"], "cessation_of_operation")

    def test_bootstrap_preserves_withdrawals_and_retirement_is_terminal(self):
        path = self.folder / "identity.sqlite3"
        store = AccessStore.initialize(path, "development")
        principal = store.bootstrap("test")["shawn"]
        cred = Credential("a" * 64, "issuer", "b" * 64, principal)
        store.bind(principal, cred.fingerprint, cred.issuer_fingerprint, environment="development")
        store.remove(principal)
        store.change_world(principal, "test", allowed=False)
        self.assertEqual(store.bootstrap("test")["shawn"], principal)
        with self.assertRaisesRegex(Denied, "world_access_denied"):
            store.authorize_world(cred, "test")
        store.change_world(principal, "test", allowed=True)
        with self.assertRaisesRegex(Denied, "character_unassigned"):
            store.authorize_character(cred, "test")
        store.assign(principal, "CHAR-000")
        store.change_credential(cred.fingerprint, "retired")
        with self.assertRaisesRegex(Denied, "credential_retired"):
            store.change_credential(cred.fingerprint, "active", checked=cred)
        with self.assertRaisesRegex(Denied, "credential_retired"):
            store.authorize_world(cred, "test")


class ActiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.domain = Domain(self.folder, "development")
        self.config = self.domain.write("server", "server")
        self.store = AccessStore.initialize(self.folder / "identity.sqlite3", "development")
        self.first = self.enroll("shawn", "human", "player", "CHAR-000")
        self.second = self.enroll("ai.elias", "ai", "ai_actor", "NPC-001")
        self.server = WorldServer("test", RuntimeTLS.load(self.config, server=True), self.store)
        self.listener = await listen(self.server, "127.0.0.1", 0)
        self.port = self.listener.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.listener.close()
        await self.server.close()
        self.listener.abort_clients()
        await self.listener.wait_closed()

    def enroll(self, alias, kind, role, character, validity=None):
        principal = self.store.provision(alias, kind, role, "test", character=character)
        config = self.domain.write(
            alias,
            "client",
            validity=validity,
            names=[x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + principal)],
        )
        leaf = pki.certificate(config.parent / "leaf.pem")
        pin = pki.fingerprint(self.domain.issuers["client"][1])
        self.store.bind(principal, pki.fingerprint(leaf), pin, environment="development")
        return principal, leaf, config

    def revoke(self, credential, role):
        signer, issuer = self.domain.issuers[role]
        source = (self.config if role == "client" else self.first[2]).parent / "peer-crl.pem"
        crl = build_crl(
            issuer,
            signer,
            2,
            [
                (credential.serial_number, utcnow(), x509.ReasonFlags.key_compromise),
            ],
        )
        replacement(source, crl.public_bytes(pki.PEM))

    async def connect(self, config):
        tls = RuntimeTLS.load(config, server=False)
        reader, writer = await asyncio.open_connection(
            "127.0.0.1",
            self.port,
            ssl=tls.context,
            server_hostname=tls.server_name,
        )
        self.addCleanup(writer.close)
        return reader, writer

    async def register(self, config):
        reader, writer = await self.connect(config)
        writer.write(HELLO)
        await writer.drain()
        self.assertEqual((await read_frame(reader))[0]["type"], "welcome")
        self.assertEqual((await read_frame(reader))[0]["type"], "snapshot")
        writer.write(encode(message("register", asset="female_pilot")))
        await writer.drain()
        self.assertEqual((await read_frame(reader))[0]["type"], "registered")
        authority, _ = await read_frame(reader)
        self.assertEqual(authority["type"], "authority")
        return reader, writer, self.server.peers[authority["session"]]

    async def ended(self, peer, reason, since, deadline=2):
        async with asyncio.timeout(deadline):
            while peer.identity in self.server.peers:
                await asyncio.sleep(0.01)
        elapsed = time.monotonic() - since
        self.assertNotIn(peer.identity, self.server.registry.avatars)
        self.assertNotIn(peer.character, self.server.character_leases)
        events = [row for row in self.store.events() if row["session"] == peer.identity]
        self.assertTrue(
            any(
                row["event"] == "simulation_grant_ended"
                and row["reason"] == reason
                and row["grant"] == peer.grant
                for row in events
            )
        )
        print(f"enforcement {reason}: {elapsed:.3f}s")

    async def test_active_revocation_reconnect_denial_and_unaffected_peer(self):
        _, _, affected = await self.register(self.first[2])
        reader, writer, unaffected = await self.register(self.second[2])
        since = time.monotonic()
        self.revoke(self.first[1], "client")
        await self.ended(affected, "certificate_revoked", since)
        before = self.server.sessions_allocated
        denied, writer2 = await self.connect(self.first[2])
        writer2.write(HELLO)
        self.assertEqual(await asyncio.wait_for(denied.read(), 2), b"")
        self.assertEqual(self.server.sessions_allocated, before)
        writer.write(encode(message("ping", nonce=24)))
        for expected in ("removed", "pong"):
            self.assertEqual((await asyncio.wait_for(read_frame(reader), 2))[0]["type"], expected)
        self.assertIn(unaffected.identity, self.server.peers)
        self.store.change_credential(affected.credential.fingerprint, "suspended")
        args = ptc_identity.parser().parse_args(
            [
                str(self.store.path),
                "development",
                "reactivate-credential",
                str(self.first[2].parent / "leaf.pem"),
                str(self.config),
            ]
        )
        with self.assertRaisesRegex(LifecycleError, "certificate_revoked"):
            ptc_identity.run(args)

    async def test_server_revocation_closes_client_and_blocks_new_hello(self):
        tls = RuntimeTLS.load(self.first[2], server=False)
        connection = Connection("127.0.0.1", self.port, 3, tls=tls)
        self.addCleanup(connection.close)
        await asyncio.to_thread(connection.open)
        self.revoke(pki.certificate(self.config.parent / "leaf.pem"), "server")
        async with asyncio.timeout(2):
            while connection.failure is None:
                await asyncio.sleep(0.01)
        self.assertEqual(connection.failure, "certificate_revoked")
        blocked = Connection(
            "127.0.0.1", self.port, 2, tls=RuntimeTLS.load(self.first[2], server=False)
        )
        with self.assertRaisesRegex(ConnectionError, "certificate_revoked"):
            await asyncio.to_thread(blocked.open)
        self.assertEqual(blocked.messages_out, 0)
        self.assertEqual(self.server.sessions_allocated, 1)

    async def test_policy_and_grant_rechecks(self):
        principal, _, config = self.first
        for reason, action, restore in (
            (
                "principal_suspended",
                lambda _: self.store.set_enabled(principal, False),
                lambda: self.store.set_enabled(principal, True),
            ),
            (
                "world_access_denied",
                lambda _: self.store.change_world(principal, "test", allowed=False),
                lambda: self.store.change_world(principal, "test", allowed=True),
            ),
            (
                "character_unassigned",
                lambda _: self.store.remove(principal),
                lambda: self.store.assign(principal, "CHAR-000"),
            ),
            (
                "simulation_grant_revoked",
                lambda peer: self.store.revoke_grant(peer.grant),
                lambda: None,
            ),
            (
                "credential_suspended",
                lambda peer: self.store.change_credential(peer.credential.fingerprint, "suspended"),
                lambda: None,
            ),
        ):
            with self.subTest(reason=reason):
                _, writer, peer = await self.register(config)
                since = time.monotonic()
                action(peer)
                obj = self.server.registry.objects[self.server.registry.avatars[peer.identity]]
                updates = self.server.updates
                writer.write(
                    encode(
                        message(
                            "update",
                            object_id=obj.identity,
                            epoch=obj.epoch,
                            activity="active",
                            state=obj.state | {"sequence": 1},
                        )
                    )
                )
                await self.ended(peer, reason, since)
                self.assertEqual(self.server.updates, updates)
                restore()
        self.assertEqual(len(self.store.characters), 8)

    async def test_idle_policy_poll_and_retirement_block_reconnect(self):
        _, _, peer = await self.register(self.first[2])
        since = time.monotonic()
        self.store.change_credential(peer.credential.fingerprint, "retired")
        await self.ended(peer, "credential_retired", since)
        before = self.server.sessions_allocated
        reader, _ = await self.connect(self.first[2])
        error, _ = await read_frame(reader)
        self.assertEqual(error["code"], "credential_retired")
        self.assertEqual(self.server.sessions_allocated, before)

    async def test_stale_mandatory_crl_invalidates_active_grant(self):
        _, _, peer = await self.register(self.first[2])
        signer, issuer = self.domain.issuers["client"]
        short = build_crl(issuer, signer, 2, seconds=3)
        source = self.config.parent / "peer-crl.pem"
        replacement(source, short.public_bytes(pki.PEM))
        async with asyncio.timeout(2):
            while self.server.tls.lifecycle.current[0] != 2:
                await asyncio.sleep(0.01)
        replacement(source, b"invalid replacement")
        expiry = time.monotonic() + (short.next_update_utc - utcnow()).total_seconds()
        await asyncio.sleep(max(0, expiry - time.monotonic()))
        await self.ended(peer, "crl_stale", expiry)

    async def test_active_expiration(self):
        start = profiles.now()
        end = start + timedelta(seconds=3)
        _, _, config = self.enroll("short-lived", "human", "player", "CHAR-000", (start, end))
        _, _, peer = await self.register(config)
        estimate = time.monotonic() + (end - utcnow()).total_seconds()
        await asyncio.sleep(max(0, estimate - time.monotonic()))
        await self.ended(peer, "credential_expired", estimate)
