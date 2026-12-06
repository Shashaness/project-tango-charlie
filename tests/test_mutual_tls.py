"""Disposable runtime trust and admission regression tests."""

import asyncio
import json
import ssl
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path
from uuid import uuid4

if find_spec("cryptography") is None:
    raise unittest.SkipTest("Run TLS fixtures with the administration dependency installed")

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from distributed.access import AccessStore
from distributed.catalog import load_catalog
from distributed.connection import Connection
from distributed.protocol import encode, message, read_frame
from distributed.server import WorldServer, listen
from distributed.tls import RuntimeTLS, TLSError, verify_leaf_profile
from tools import pki_profiles as profiles
from tools import pki_store as pki
from tools.pki_lifecycle import build_crl

HELLO = encode(message("hello", compatibility=load_catalog()[0]))
PRINCIPAL = str(uuid4())


def certificate(environment, role, key, signer, issuer, names=(), validity=None, overrides=None):
    if validity is None and names is not False and not overrides:
        return profiles.build_certificate(
            environment, role, key.public_key(), signer, issuer, x509.random_serial_number(), names
        )
    start, end = validity or (profiles.now(), profiles.now() + timedelta(days=1))
    builder = (
        x509.CertificateBuilder()
        .subject_name(profiles.subject(environment, role))
        .issuer_name(issuer.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(end)
    )
    replacements = dict(overrides or {})
    if names is False:
        names = [x509.DNSName("unused.invalid")]
        replacements[x509.SubjectAlternativeName] = None
    for value, critical in profiles.extensions(
        role, key.public_key(), signer.public_key(), names
    ):
        replacement = replacements.get(type(value), (value, critical))
        if replacement is not None:
            builder = builder.add_extension(*replacement)
    return builder.sign(signer, hashes.SHA256())


class Domain:
    def __init__(self, directory, environment):
        self.directory = directory
        self.environment = environment
        key = pki.new_key()
        self.root_key = key
        self.root = certificate(environment, "root", key, key, None)
        self.issuers = {role: self.issuer(role) for role in ("server", "client")}

    def issuer(self, role):
        signer = pki.new_key()
        return signer, certificate(self.environment, f"{role}-ca", signer, self.root_key, self.root)

    def write(
        self, label, role, *, names=None, issuing=None, purpose=None, validity=None, overrides=None
    ):
        key = pki.new_key()
        signer, issuer = issuing or self.issuers[role]
        peer_key, peer = self.issuers["client" if role == "server" else "server"]
        if names is None:
            names = (
                [profiles.endpoint("localhost"), profiles.endpoint("127.0.0.1")]
                if role == "server"
                else [x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + PRINCIPAL)]
            )
        leaf = certificate(
            self.environment, purpose or role, key, signer, issuer, names, validity, overrides
        )
        with pki.output_directory(self.directory / label) as folder:
            pki.write(
                folder / "leaf.pem", leaf.public_bytes(pki.PEM) + issuer.public_bytes(pki.PEM)
            )
            pki.write(folder / "issuer.pem", peer.public_bytes(pki.PEM))
            pki.write(folder / "peer-crl.pem", build_crl(peer, peer_key, 1).public_bytes(pki.PEM))
            pki.write(
                folder / "private.key",
                key.private_bytes(
                    pki.PEM, pki.serialization.PrivateFormat.PKCS8, pki.serialization.NoEncryption()
                ),
            )
            config = dict(
                environment=self.environment,
                certificate_chain="leaf.pem",
                private_key="private.key",
                peer_issuer="issuer.pem",
                peer_issuer_sha256=pki.fingerprint(peer),
                peer_crl="peer-crl.pem",
                crl_checkpoint="crl-checkpoint.sqlite3",
                crl_refresh_seconds="1",
            )
            if role == "client":
                config["server_name"] = "localhost"
            path = folder / "tls.json"
            pki.write(path, json.dumps(config).encode())
        return path


class MutualTLSTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="ptc-tls-security-")
        cls.addClassCleanup(directory.cleanup)
        cls.directory = Path(directory.name)
        cls.dev = Domain(cls.directory, "development")
        # Production-equivalent label, with isolated disposable keys and no operational CA state.
        cls.other = Domain(cls.directory, "production")
        cls.dev_server = cls.dev.write("dev-server", "server")
        cls.dev_client = cls.dev.write("dev-client", "client")
        cls.other_server = cls.other.write("other-server", "server")
        cls.other_client = cls.other.write("other-client", "client")
        local = Domain(cls.directory, "local")
        cls.local_server = local.write("local-server", "server")
        cls.local_client = local.write("local-client", "client")
        cls.access = {}
        for domain, path in (
            (cls.dev, cls.dev_client),
            (cls.other, cls.other_client),
            (local, cls.local_client),
        ):
            env = domain.environment
            store = AccessStore.initialize(
                cls.directory / f"{env}.sqlite3", env, approve_production=True
            )
            store.provision("tls-test", "human", "player", "test", principal=PRINCIPAL)
            leaf = pki.certificate(path.parent / "leaf.pem")
            store.bind(
                PRINCIPAL,
                pki.fingerprint(leaf),
                pki.fingerprint(domain.issuers["client"][1]),
                environment=env,
            )
            cls.access[env] = store

    async def listener(self, config):
        loop = asyncio.get_running_loop()
        loop.set_debug(False)
        tls = RuntimeTLS.load(config, server=True)
        server = WorldServer("test", tls, self.access[tls.environment])
        listener = await listen(server, "127.0.0.1", 0, handshake_timeout=0.25)

        async def cleanup():
            listener.close()
            await server.close()
            listener.abort_clients()
            await listener.wait_closed()

        self.addAsyncCleanup(cleanup)
        return server, listener.sockets[0].getsockname()[1]

    async def open(self, port, context=None, name=None):
        return await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port, ssl=context, server_hostname=name), 2
        )

    async def rejected(self, server, port, context=None, name=None, send=True):
        writer = None
        try:
            reader, writer = await self.open(port, context, name)
            if send:
                writer.write(HELLO)
                await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except OSError:
                    pass
        self.assertEqual(server.sessions_allocated, 0)
        self.assertEqual(server.received, 0)
        self.assertEqual(server.sent, 0)
        self.assertFalse(server.registry.avatars)

    def client_with(self, credential, trust=None):
        tls = RuntimeTLS.load(trust or self.dev_client, server=False)
        tls.context.load_cert_chain(
            credential.parent / "leaf.pem", credential.parent / "private.key"
        )
        return tls

    async def test_success_dns_ip_principal_and_cleanup(self):
        server, port = await self.listener(self.dev_server)
        tls = RuntimeTLS.load(self.dev_client, server=False)
        for name in ("localhost", "127.0.0.1"):
            reader, writer = await self.open(port, tls.context, name)
            self.assertIsNone(tls.peer(writer, client=False).principal)
            writer.write(HELLO)
            await writer.drain()
            self.assertEqual((await read_frame(reader))[0]["type"], "welcome")
            self.assertEqual((await read_frame(reader))[0]["type"], "snapshot")
            (peer,) = server.peers.values()
            self.assertEqual(peer.credential.principal, PRINCIPAL)
            self.assertEqual(peer.credential.issuer, "PTC development client-ca")
            writer.close()
            await writer.wait_closed()
        self.assertEqual(server.sessions_allocated, 2)
        async with asyncio.timeout(2):
            while server.peers:
                await asyncio.sleep(0.01)

    async def test_valid_tls_with_unknown_unbound_or_suspended_identity_gets_no_snapshot(self):
        server, port = await self.listener(self.dev_server)
        unbound = self.dev.write("unbound-client", "client")
        unknown = self.dev.write(
            "unknown-client",
            "client",
            names=[x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + str(uuid4()))],
        )
        for expected, credential in (
            ("unknown_principal", unknown),
            ("credential_not_bound", unbound),
            ("principal_suspended", self.dev_client),
        ):
            if expected == "principal_suspended":
                server.access.set_enabled(PRINCIPAL, False)
            writer = None
            try:
                tls = self.client_with(credential)
                reader, writer = await self.open(port, tls.context, tls.server_name)
                error, _ = await read_frame(reader)
                self.assertEqual((error["type"], error["code"]), ("error", expected))
                self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
                self.assertEqual(server.sessions_allocated, 0)
                self.assertEqual(server.received, 0)
                self.assertFalse(server.registry.avatars)
            finally:
                if writer is not None:
                    writer.close()
                    await writer.wait_closed()
                if expected == "principal_suspended":
                    server.access.set_enabled(PRINCIPAL, True)

    async def test_observer_gets_world_snapshot_but_cannot_register(self):
        server, port = await self.listener(self.dev_server)
        identity = server.access.provision("world-observer", "service", "observer", "test")
        path = self.dev.write(
            "observer-client",
            "client",
            names=[x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + identity)],
        )
        leaf = pki.certificate(path.parent / "leaf.pem")
        issuer = self.dev.issuers["client"][1]
        server.access.bind(
            identity, pki.fingerprint(leaf), pki.fingerprint(issuer), environment="development"
        )
        tls = self.client_with(path)
        reader, writer = await self.open(port, tls.context, tls.server_name)
        try:
            writer.write(HELLO)
            await writer.drain()
            self.assertEqual((await read_frame(reader))[0]["type"], "welcome")
            self.assertEqual((await read_frame(reader))[0]["type"], "snapshot")
            before = server.registry.snapshot()
            writer.write(encode(message("register", asset="female_pilot")))
            await writer.drain()
            error, _ = await read_frame(reader)
            self.assertEqual((error["type"], error["code"]), ("error", "character_role_denied"))
            self.assertEqual(server.registry.snapshot(), before)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_pending_budget_released_after_timeout(self):
        from distributed.limits import Limits

        tls = RuntimeTLS.load(self.dev_server, server=True)
        server = WorldServer("test", tls, self.access["development"], Limits(source_pending=1))
        listener = await listen(server, "127.0.0.1", 0, handshake_timeout=0.2)
        port = listener.sockets[0].getsockname()[1]
        first = second = None
        try:
            reader, first = await self.open(port)
            async with asyncio.timeout(1):
                while listener.pending != 1:
                    await asyncio.sleep(0)
            denied, second = await self.open(port)
            self.assertEqual(await asyncio.wait_for(denied.read(), 1), b"")
            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
            self.assertEqual(listener.pending, 0)
            self.assertEqual(listener.maximum_pending, 1)
            self.assertFalse(listener.pending_by_source)
            self.assertEqual(server.sessions_allocated, 0)
            events = server.telemetry.stats()["events"]
            self.assertEqual(events["tcp:source_pending_limit:denied"], 1)
            self.assertEqual(events["tls:handshake_timeout:denied"], 1)
        finally:
            for writer in (first, second):
                if writer is not None:
                    writer.close()
                    await writer.wait_closed()
            listener.close()
            listener.abort_clients()
            await listener.wait_closed()

    async def test_plaintext_and_handshake_timeout(self):
        server, port = await self.listener(self.dev_server)
        await self.rejected(server, port)
        await self.rejected(server, port, send=False)

    async def test_old_tls_and_missing_client_certificate(self):
        server, port = await self.listener(self.dev_server)
        tls = self.client_with(self.dev_client)
        tls.context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.context.maximum_version = ssl.TLSVersion.TLSv1_2
        await self.rejected(server, port, tls.context, tls.server_name)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        context.load_verify_locations(self.dev_client.parent / "issuer.pem")
        await self.rejected(server, port, context, "localhost")

    async def test_wrong_issuer_purpose_and_dates(self):
        server, port = await self.listener(self.dev_server)
        now = profiles.now()
        for label, options in (
            ("sibling-client-issuer", {"issuing": self.dev.issuer("client")}),
            ("root-signed", {"issuing": (self.dev.root_key, self.dev.root)}),
            ("wrong-branch", {"issuing": self.dev.issuers["server"]}),
            ("wrong-purpose", {"purpose": "server", "names": [profiles.endpoint("localhost")]}),
            ("expired", {"validity": (now - timedelta(days=2), now - timedelta(days=1))}),
            ("not-yet-valid", {"validity": (now + timedelta(days=1), now + timedelta(days=2))}),
        ):
            with self.subTest(label=label):
                tls = self.client_with(self.dev.write(label, "client", **options))
                await self.rejected(server, port, tls.context, tls.server_name)

    async def test_cross_environment_both_directions_and_untrusted_server(self):
        dev_server, dev_port = await self.listener(self.dev_server)
        other_server, other_port = await self.listener(self.other_server)
        local_server, local_port = await self.listener(self.local_server)
        for server, port, credential, trust in (
            (dev_server, dev_port, self.other_client, self.dev_client),
            (other_server, other_port, self.dev_client, self.other_client),
            (other_server, other_port, self.dev_client, self.dev_client),
            (dev_server, dev_port, self.local_client, self.dev_client),
            (local_server, local_port, self.dev_client, self.local_client),
        ):
            tls = self.client_with(credential, trust)
            await self.rejected(server, port, tls.context, tls.server_name)

    async def test_incorrect_server_identity_and_client_worker_error(self):
        server, port = await self.listener(self.dev_server)
        tls = self.client_with(self.dev_client)
        for name in ("wrong.example", "127.0.0.2"):
            await self.rejected(server, port, tls.context, name)
        connection = Connection("127.0.0.1", port, 2, tls=replace(tls, server_name="wrong.example"))
        with self.assertRaisesRegex(ConnectionError, "TLS peer verification failed"):
            await asyncio.to_thread(connection.open)
        self.assertEqual(server.sessions_allocated, 0)

    async def test_missing_or_malformed_principal(self):
        server, port = await self.listener(self.dev_server)
        for index, names in enumerate(
            (
                False,
                [x509.DNSName("localhost")],
                [x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + "invalid")],
                [
                    x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + PRINCIPAL),
                    x509.DNSName("localhost"),
                ],
            )
        ):
            with self.subTest(names=names):
                tls = self.client_with(self.dev.write(f"bad-san-{index}", "client", names=names))
                await self.rejected(server, port, tls.context, tls.server_name)

    async def test_present_empty_san_is_rejected(self):
        server, port = await self.listener(self.dev_server)
        san_oid = x509.ExtensionOID.SUBJECT_ALTERNATIVE_NAME
        empty_san = x509.UnrecognizedExtension(san_oid, bytes.fromhex("30 00"))
        config = self.dev.write(
            "empty-san", "client", overrides={x509.SubjectAlternativeName: (empty_san, False)}
        )
        leaf = pki.certificate(config.parent / "leaf.pem")
        leaf.verify_directly_issued_by(self.dev.issuers["client"][1])
        der = leaf.public_bytes(pki.serialization.Encoding.DER)
        # Extension sequence, SAN OID, then the OCTET STRING containing empty GeneralNames.
        self.assertEqual(der.count(bytes.fromhex("30 09 06 03 55 1d 11 04 02 30 00")), 1)
        with self.assertRaises(TLSError):
            verify_leaf_profile(der, client=True)
        tls = self.client_with(config)
        await self.rejected(server, port, tls.context, tls.server_name)

    async def test_wrong_server_purpose(self):
        config = self.dev.write("wrong-server-purpose", "server", purpose="client")
        server, port = await self.listener(config)
        tls = self.client_with(self.dev_client)
        await self.rejected(server, port, tls.context, tls.server_name)

    async def test_same_root_server_sibling_issuer_is_rejected(self):
        config = self.dev.write("sibling-server", "server", issuing=self.dev.issuer("server"))
        server, port = await self.listener(config)
        tls = self.client_with(self.dev_client)
        await self.rejected(server, port, tls.context, tls.server_name)

    async def test_runtime_leaf_profile_in_both_directions(self):
        from cryptography.x509.oid import ExtendedKeyUsageOID, ObjectIdentifier

        for role in ("server", "client"):
            intended = profiles.PURPOSE[role]
            other = profiles.PURPOSE["server" if role == "client" else "client"]
            usage = x509.KeyUsage(True, False, False, False, False, False, False, False, False)
            for label, extension, replacement, runtime_rejects in (
                ("missing-eku", x509.ExtendedKeyUsage, None, True),
                (
                    "incorrect-eku",
                    x509.ExtendedKeyUsage,
                    (x509.ExtendedKeyUsage([other]), False),
                    False,
                ),
                (
                    "dual-eku",
                    x509.ExtendedKeyUsage,
                    (x509.ExtendedKeyUsage([intended, other]), False),
                    True,
                ),
                (
                    "any-eku",
                    x509.ExtendedKeyUsage,
                    (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE]), False),
                    False,
                ),
                (
                    "extra-eku",
                    x509.ExtendedKeyUsage,
                    (x509.ExtendedKeyUsage([intended, ExtendedKeyUsageOID.CODE_SIGNING]), False),
                    True,
                ),
                (
                    "extra-unknown-eku",
                    x509.ExtendedKeyUsage,
                    (
                        x509.ExtendedKeyUsage([intended, ObjectIdentifier("1.3.6.1.4.1.99999.1")]),
                        False,
                    ),
                    True,
                ),
                ("missing-ku", x509.KeyUsage, None, True),
                (
                    "no-signature",
                    x509.KeyUsage,
                    (
                        x509.KeyUsage(False, False, True, False, False, False, False, False, False),
                        True,
                    ),
                    False,
                ),
                ("noncritical-ku", x509.KeyUsage, (usage, False), True),
                ("ca-leaf", x509.BasicConstraints, (x509.BasicConstraints(True, 0), True), False),
                ("missing-constraints", x509.BasicConstraints, None, True),
            ):
                with self.subTest(role=role, case=label):
                    path = self.dev.write(
                        f"{role}-{label}", role, overrides={extension: replacement}
                    )
                    if role == "client":
                        server, port = await self.listener(self.dev_server)
                        tls = self.client_with(path)
                        if runtime_rejects:
                            with self.assertLogs("distributed.server", level="WARNING") as logs:
                                await self.rejected(server, port, tls.context, tls.server_name)
                            self.assertIn("TLS peer rejected", logs.output[0])
                        else:
                            await self.rejected(server, port, tls.context, tls.server_name)
                    else:
                        server, port = await self.listener(path)
                        tls = self.client_with(self.dev_client)
                        connection = Connection("127.0.0.1", port, 2, tls=tls)
                        with self.assertRaises(ConnectionError) as error:
                            await asyncio.to_thread(connection.open)
                        if runtime_rejects:
                            self.assertIn("peer certificate", str(error.exception).lower())
                            self.assertIsNotNone(connection.transport_ms)
                        self.assertEqual(connection.messages_out, 0)
                        self.assertEqual(connection.messages_in, 0)
                        self.assertEqual(server.received, 0)
                        self.assertEqual(server.sent, 0)
                        self.assertEqual(server.sessions_allocated, 0)
                        self.assertFalse(server.registry.avatars)

    async def test_verified_wildcard_is_outside_the_ptc_server_profile(self):
        config = self.dev.write("wildcard-server", "server", names=[x509.DNSName("*.example.test")])
        server, port = await self.listener(config)
        tls = replace(self.client_with(self.dev_client), server_name="ptc.example.test")
        connection = Connection("127.0.0.1", port, 2, tls=tls)
        with self.assertRaisesRegex(ConnectionError, "Invalid DNS or IP server identity"):
            await asyncio.to_thread(connection.open)
        self.assertIsNotNone(connection.transport_ms)
        self.assertEqual(connection.messages_out, 0)
        self.assertEqual(server.received, 0)
        self.assertEqual(server.sessions_allocated, 0)
        self.assertEqual(server.sent, 0)
        self.assertFalse(server.registry.avatars)

    def test_missing_malformed_and_incompatible_configuration(self):
        client = self.dev.write("config-check", "client")
        original = client.read_text()
        cases = [
            "{",
            json.dumps(
                json.loads(original) | {"private_key": str(self.dev_server.parent / "private.key")}
            ),
            json.dumps(json.loads(original) | {"peer_issuer_sha256": "0" * 64}),
            json.dumps(json.loads(original) | {"environment": "production"}),
            json.dumps(json.loads(original) | {"peer_issuer": "missing.pem"}),
            json.dumps(json.loads(original) | {"server_name": ""}),
        ]
        for value in cases:
            client.write_text(value)
            with self.assertRaises(TLSError):
                RuntimeTLS.load(client, server=False)
        client.unlink()
        with self.assertRaises(TLSError):
            RuntimeTLS.load(client, server=False)
