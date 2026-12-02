"""Disposable development and isolated trust-domain PKI acceptance tests."""

import json
import secrets
import shutil
import subprocess
import tempfile
import unittest
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

if find_spec("cryptography") is None:
    raise unittest.SkipTest("Install requirements-pki.txt to run PKI acceptance tests")

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from tools import pki_profiles as profiles
from tools import pki_store as pki
from tools import ptc_pki

PASSWORD = secrets.token_hex(24).encode("ascii")


class PKITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        cls.store, cls.keys = cls.authorities(cls.base / "primary")
        # Take the root key offline before any leaf issuance.
        cls.keys["root"].rename(cls.base / "offline-root")
        cls.server = cls.store.issue(
            "server",
            cls.base / "server",
            cls.keys["server-ca"],
            PASSWORD,
            approved=True,
            endpoints=["PTC.Example.test", "192.0.2.4", "2001:db8::4"],
            key_password=PASSWORD,
        )
        cls.identity = str(uuid4())
        cls.client = cls.store.issue(
            "client",
            cls.base / "client",
            cls.keys["client-ca"],
            PASSWORD,
            approved=True,
            principal_id=cls.identity,
            identity_class="human",
            key_password=PASSWORD,
            package_password=PASSWORD,
        )

    @classmethod
    def authorities(cls, folder, issuer_days=None):
        folder.mkdir()
        store = pki.Store.initialize(folder / "trust", "development")
        keys = {}
        for role in ("root", "server-ca", "client-ca"):
            custody = folder / role
            store.create_authority(
                role,
                custody,
                PASSWORD,
                keys.get("root"),
                PASSWORD,
                days=None if role == "root" else issuer_days,
            )
            keys[role] = custody / "private.key"
        return store, keys

    def test_profiles_validity_and_chains(self):
        root = self.store.authority("root")
        profiles.check_certificate(root, root, "development", "root")
        self.assertEqual(root.not_valid_after_utc - root.not_valid_before_utc, timedelta(days=7300))
        for role, leaf in (("server", self.server), ("client", self.client)):
            with self.subTest(role=role):
                issuer, _ = self.store.verify(leaf, role)
                self.assertEqual(
                    issuer.not_valid_after_utc - issuer.not_valid_before_utc, timedelta(days=1825)
                )
                self.assertEqual(
                    leaf.not_valid_after_utc - leaf.not_valid_before_utc,
                    timedelta(days=profiles.DAYS[role]),
                )
        rows = self.store.inventory()["serial_reservations"]
        pairs = {(row["issuer"], row["serial"]) for row in rows}
        self.assertEqual(len(pairs), len(rows))

    def test_purposes_endpoint_and_principal(self):
        for name in ("ptc.example.test", "192.0.2.4", "2001:db8::4"):
            self.store.verify(self.server, "server", name)
        with self.assertRaises(ValueError):
            self.store.verify(self.server, "server", "different.example.test")
        with self.assertRaises(ValueError):
            self.store.verify(self.client, "server")
        names = self.client.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        self.assertEqual(
            list(names), [x509.UniformResourceIdentifier(profiles.PRINCIPAL_URI + self.identity)]
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.store.issue(
                "server",
                self.base / "bad-key",
                self.keys["client-ca"],
                PASSWORD,
                approved=True,
                endpoints=["ptc.example.test"],
                key_password=PASSWORD,
            )

    def test_cross_store_and_invalid_chain(self):
        other, _ = self.authorities(self.base / "other")
        with self.assertRaises((ValueError, InvalidSignature)):
            other.verify(self.client, "client")
        with self.assertRaisesRegex(ValueError, "profile subject"):
            root = self.store.authority("root")
            profiles.check_certificate(root, root, "production", "root")
        der = self.client.public_bytes(serialization.Encoding.DER)
        tampered = x509.load_der_x509_certificate(der[:-1] + bytes([der[-1] ^ 1]))
        with self.assertRaises(InvalidSignature):
            self.store.verify(tampered, "client")

    def test_approved_csr_and_key_reuse(self):
        request_dir = self.base / "enrollment"
        csr = pki.create_csr(request_dir, PASSWORD)
        output = self.base / "approved"
        options = dict(principal_id=str(uuid4()), identity_class="ai", csr=csr)
        arguments = ("client", output, self.keys["client-ca"], PASSWORD)
        with self.assertRaisesRegex(ValueError, "authorization"):
            self.store.issue(*arguments, approved=False, **options)
        self.assertFalse(output.exists())
        leaf = self.store.issue(*arguments, approved=True, **options)
        self.assertEqual(
            leaf.public_key(), pki.read_key(request_dir / "private.key", PASSWORD).public_key()
        )
        self.assertFalse((output / "private.key").exists())
        profile = json.loads((output / "connection.ptc-profile.json").read_text())
        self.assertEqual(profile["identity_class"], "ai")
        self.assertEqual(profile["principal"], options["principal_id"])
        with self.assertRaisesRegex(ValueError, "already been issued"):
            self.store.issue(
                "client",
                self.base / "key-reuse",
                self.keys["client-ca"],
                PASSWORD,
                approved=True,
                **options,
            )

    def test_invalid_and_overprivileged_csr(self):
        name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "fixture")])
        builder = x509.CertificateSigningRequestBuilder().subject_name(name)
        key = pki.new_key()
        valid = builder.sign(key, hashes.SHA256()).public_bytes(serialization.Encoding.DER)
        invalid = x509.load_der_x509_csr(valid[:-1] + bytes([valid[-1] ^ 1]))
        forbidden = builder.add_extension(x509.BasicConstraints(True, 0), True).sign(
            key, hashes.SHA256()
        )
        wrong_key = builder.sign(rsa.generate_private_key(65537, 2048), hashes.SHA256())
        for csr in (invalid, forbidden, wrong_key):
            with self.subTest(csr=csr), self.assertRaises(ValueError):
                profiles.verify_csr(csr)

    def test_package_and_file_protection(self):
        directory = self.base / "client"
        package = (directory / "credential.p12").read_bytes()
        self.assertEqual(self.store.import_check(package, PASSWORD), self.client)
        with self.assertRaises(ValueError):
            self.store.import_check(package, b"incorrect")
        key_path = directory / "private.key"
        encrypted = key_path.read_bytes()
        self.assertTrue(encrypted.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        for path in directory.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            pki.create_csr(directory, PASSWORD)
        self.assertEqual(key_path.read_bytes(), encrypted)
        key_path.chmod(0o644)
        try:
            with self.assertRaisesRegex(ValueError, "owner-only"):
                pki.read_key(key_path, PASSWORD)
        finally:
            key_path.chmod(0o600)

    def test_issuer_expiry_clips_leaf(self):
        store, keys = self.authorities(self.base / "short", issuer_days=1)
        leaf = store.issue(
            "server",
            self.base / "clipped",
            keys["server-ca"],
            PASSWORD,
            approved=True,
            endpoints=["ptc.example.test"],
            key_password=PASSWORD,
        )
        issuer, _ = store.verify(leaf, "server")
        self.assertEqual(leaf.not_valid_after_utc, issuer.not_valid_after_utc)
        with patch.object(profiles, "now", return_value=issuer.not_valid_after_utc):
            with self.assertRaisesRegex(ValueError, "outside its validity"):
                store.verify(leaf, "server")

    def test_production_guard_and_runtime_separation(self):
        with self.assertRaisesRegex(ValueError, "production"):
            pki.Store.initialize(self.base / "production", "production")
        self.assertFalse(list(self.store.path.rglob("*.key")))
        server_files = {path.name for path in (self.base / "server").iterdir()}
        self.assertEqual(server_files, {"certificate.pem", "chain.pem", "private.key"})
        server_key = pki.read_key(self.base / "server" / "private.key", PASSWORD)
        self.assertEqual(server_key.public_key(), self.server.public_key())
        for role in self.keys:
            self.assertNotEqual(server_key.public_key(), self.store.authority(role).public_key())
        with self.assertRaisesRegex(ValueError, "outside the repo"):
            pki.Store.initialize(pki.REPOSITORY / "secrets" / "pki-fixture", "development")
        for filename in ("requirements.txt", "server.py", "distributed/server.py"):
            text = (pki.REPOSITORY / filename).read_text()
            self.assertNotIn("cryptography", text)
            self.assertNotIn("BEGIN PRIVATE KEY", text)

    def test_cli_requires_approval_and_binds_csr_fingerprint(self):
        parser = ptc_pki.parser()
        with patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                parser.parse_args(["issue-server", "trust", "key", "out", "--san", "localhost"])
        request = self.base / "cli-request"
        pki.create_csr(request, PASSWORD)
        args = parser.parse_args(
            [
                "sign-csr",
                str(self.store.path),
                str(self.keys["client-ca"]),
                str(self.base / "cli-out"),
                str(request / "request.csr"),
                "--approve",
                "--csr-sha256",
                "0" * 64,
                "--new-principal",
                "--identity-class",
                "service",
            ]
        )
        with self.assertRaisesRegex(ValueError, "approved fingerprint"):
            ptc_pki.run(args)

    def test_cli_end_to_end(self):
        directory = self.base / "cli"
        directory.mkdir()
        trust = directory / "trust"
        root = directory / "root"
        issuer = directory / "issuer"
        output = directory / "client"
        parser = ptc_pki.parser()
        commands = [
            ["init", trust, "development"],
            ["create-ca", trust, "root", root],
            ["create-ca", trust, "client-ca", issuer, "--root-key", root / "private.key"],
            [
                "issue-client",
                trust,
                issuer / "private.key",
                output,
                "--approve",
                "--new-principal",
                "--identity-class",
                "service",
            ],
            ["verify", trust, output / "certificate.pem", "client"],
            ["check-package", trust, output / "credential.p12"],
            [
                "export-client",
                trust,
                output / "certificate.pem",
                output / "private.key",
                directory / "repackaged",
            ],
            ["prepare-client", trust, output / "credential.p12", directory / "prepared"],
            ["inventory", trust],
        ]
        with patch.object(ptc_pki, "secret", return_value=PASSWORD):
            results = [
                ptc_pki.run(parser.parse_args(list(map(str, command)))) for command in commands
            ]
        self.assertEqual(results[3]["sha256"], results[5]["sha256"])
        prepared = directory / "prepared"
        certificates = x509.load_pem_x509_certificates((prepared / "leaf-chain.pem").read_bytes())
        self.assertEqual(len(certificates), 2)
        self.assertEqual(pki.fingerprint(certificates[0]), results[3]["sha256"])
        self.assertEqual(
            pki.read_key(prepared / "private.key", PASSWORD).public_key(),
            certificates[0].public_key(),
        )
        self.assertEqual(results[-1]["serial_reservations"][-1]["identity_class"], "service")

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL executable unavailable")
    def test_independent_openssl_strict_verification(self):
        for role in ("client", "server"):
            with self.subTest(role=role):
                command = [
                    "openssl",
                    "verify",
                    "-x509_strict",
                    "-purpose",
                    f"ssl{role}",
                    "-CAfile",
                    str(self.store.path / "root.pem"),
                    "-untrusted",
                    str(self.store.path / f"{role}-ca.pem"),
                    str(self.base / role / "certificate.pem"),
                ]
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                if role == "server":
                    for option, name in (
                        ("-verify_hostname", "ptc.example.test"),
                        ("-verify_ip", "192.0.2.4"),
                        ("-verify_ip", "2001:db8::4"),
                    ):
                        result = subprocess.run(
                            [*command[:-1], option, name, command[-1]],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                command[4] = "sslclient" if role == "server" else "sslserver"
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
