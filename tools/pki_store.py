"""Offline PTC trust inventory, encrypted keys, and credential provisioning."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12

from tools import pki_profiles as profiles

REPOSITORY = Path(__file__).resolve().parents[1]
PEM = serialization.Encoding.PEM


def external(path):
    path = Path(path).expanduser().resolve()
    profiles.require(not path.is_relative_to(REPOSITORY), "PKI artifacts must be outside the repo")
    return path


def private_directory(path):
    info = path.stat()
    profiles.require(
        stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
        f"Expected an owner-only directory: {path}",
    )


def write(path, data):
    with open(path, "xb", opener=private_open) as stream:
        stream.write(data)


def private_open(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW, 0o600)


@contextmanager
def output_directory(path):
    path = external(path)
    path.mkdir(mode=0o700)
    path.chmod(0o700)
    try:
        yield path
    except BaseException:
        rmtree(path)
        raise


def password_bytes(password):
    profiles.require(bool(password) and b"\x00" not in password, "Expected a nonempty password")
    return password


def key_bytes(key, password):
    return key.private_bytes(
        PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password_bytes(password)),
    )


def read_key(path, password):
    path = external(path)
    private_directory(path.parent)
    with open(path, "rb", opener=private_open) as stream:
        info = os.fstat(stream.fileno())
        profiles.require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "Private key must be an owner-only regular file",
        )
        data = stream.read()
    key = serialization.load_pem_private_key(data, password_bytes(password))
    profiles.public_key(key.public_key())
    return key


def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def certificate(path):
    return x509.load_pem_x509_certificate(Path(path).read_bytes())


def fingerprint(cert):
    return cert.fingerprint(hashes.SHA256()).hex()


def summary(cert):
    return {
        "subject": cert.subject.rfc4514_string(),
        "issuer": cert.issuer.rfc4514_string(),
        "serial": format(cert.serial_number, "x"),
        "sha256": fingerprint(cert),
        "not_before": cert.not_valid_before_utc.isoformat(),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "extensions": {ext.oid.dotted_string: str(ext.value) for ext in cert.extensions},
    }


class Store:
    def __init__(self, path):
        self.path = external(path)
        private_directory(self.path)
        self.environment = (self.path / "environment").read_text().strip()
        profiles.require(self.environment in ("development", "production"), "Unknown environment")

    @classmethod
    def initialize(cls, path, environment, authorize_production=False):
        profiles.require(environment in ("development", "production"), "Unknown environment")
        profiles.require(
            environment != "production" or authorize_production,
            "Explicit production initialization authorization is required",
        )
        with output_directory(path) as folder:
            write(folder / "environment", (environment + "\n").encode())
            write(folder / "inventory.sqlite3", b"")
            with closing(sqlite3.connect(folder / "inventory.sqlite3")) as db, db:
                db.execute(
                    """CREATE TABLE issued (
                        issuer TEXT, serial TEXT, public_key BLOB UNIQUE, profile TEXT,
                        principal TEXT, identity_class TEXT, PRIMARY KEY (issuer, serial)
                    )"""
                )
        return cls(path)

    def authority(self, role):
        return certificate(self.path / f"{role}.pem")

    def verify(self, cert, purpose, name=None):
        profiles.require(purpose in profiles.PURPOSE, "Expected server or client purpose")
        root = self.authority("root")
        issuer_role = f"{purpose}-ca"
        issuer = self.authority(issuer_role)
        profiles.check_certificate(root, root, self.environment, "root")
        profiles.check_certificate(issuer, root, self.environment, issuer_role)
        profiles.require(
            cert.public_key() != root.public_key(),
            "Leaf must use a key independent of the trust root",
        )
        names = profiles.check_certificate(cert, issuer, self.environment, purpose)
        if name is not None:
            profiles.require(
                purpose == "server" and profiles.endpoint(name) in names,
                "Certificate SAN does not match requested endpoint",
            )
        return issuer, root

    @contextmanager
    def reserve(self, issuer, key, role, principal_id=None, identity_class=None):
        public = key.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        issuer_id = fingerprint(issuer) if issuer else "self"
        with closing(sqlite3.connect(self.path / "inventory.sqlite3")) as db:
            while True:
                serial = x509.random_serial_number()
                try:
                    db.execute(
                        "INSERT INTO issued VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            issuer_id,
                            format(serial, "x"),
                            public,
                            role,
                            principal_id,
                            identity_class,
                        ),
                    )
                    break
                except sqlite3.IntegrityError:
                    if db.execute(
                        "SELECT 1 FROM issued WHERE public_key = ?", (public,)
                    ).fetchone():
                        raise ValueError("This public key has already been issued in this store")
            # Keep reservations even if writing the credential subsequently fails.
            db.commit()
        yield serial

    def create_authority(
        self,
        role,
        custody,
        password,
        root_key=None,
        root_password=None,
        days=None,
        authorize_production=False,
    ):
        profiles.require(role in ("root", "server-ca", "client-ca"), "Invalid authority role")
        profiles.require(
            self.environment != "production" or authorize_production,
            "Explicit production CA creation authorization is required",
        )
        custody = external(custody)
        cert_path = self.path / f"{role}.pem"
        profiles.require(not cert_path.exists(), "Authority certificate already exists")
        key = new_key()
        issuer = None
        signer = key
        if role != "root":
            issuer = self.authority("root")
            profiles.check_certificate(issuer, issuer, self.environment, "root")
            signer = read_key(root_key, root_password)
            profiles.require(
                signer.public_key() == issuer.public_key(),
                "Root private key does not match the root certificate",
            )
        with self.reserve(issuer, key.public_key(), role) as serial:
            cert = profiles.build_certificate(
                self.environment,
                role,
                key.public_key(),
                signer,
                issuer,
                serial,
                days=days,
            )
            with output_directory(custody) as folder:
                write(folder / "private.key", key_bytes(key, password))
                with TemporaryDirectory(dir=self.path) as staging:
                    staged = Path(staging) / "certificate.pem"
                    write(staged, cert.public_bytes(PEM))
                    os.link(staged, cert_path)
        return cert

    def issue(
        self,
        role,
        output,
        issuer_key,
        issuer_password,
        *,
        approved,
        endpoints=(),
        principal_id=None,
        identity_class=None,
        csr=None,
        key_password=None,
        package_password=None,
        days=None,
    ):
        profiles.require(approved, "Explicit issuance authorization is required")
        profiles.require(role in profiles.PURPOSE, "Invalid leaf role")
        issuer_role = f"{role}-ca"
        issuer = self.authority(issuer_role)
        root = self.authority("root")
        profiles.check_certificate(root, root, self.environment, "root")
        profiles.check_certificate(issuer, root, self.environment, issuer_role)
        signer = read_key(issuer_key, issuer_password)
        profiles.require(
            signer.public_key() == issuer.public_key(),
            "Issuing key does not match the selected issuer",
        )
        if role == "server":
            profiles.require(
                csr is None and principal_id is None and identity_class is None,
                "Server issuance requires endpoint identities",
            )
            names = list(dict.fromkeys(profiles.endpoint(value) for value in endpoints))
            profiles.require(bool(names), "At least one server SAN is required")
        else:
            profiles.require(
                not endpoints and identity_class in profiles.CLASSES,
                "Select a client identity class",
            )
            names = [
                x509.UniformResourceIdentifier(
                    profiles.PRINCIPAL_URI + profiles.principal(principal_id)
                )
            ]
        key = None if csr is not None else new_key()
        public = profiles.verify_csr(csr) if csr is not None else key.public_key()
        with output_directory(output) as folder:
            with self.reserve(issuer, public, role, principal_id, identity_class) as serial:
                cert = profiles.build_certificate(
                    self.environment,
                    role,
                    public,
                    signer,
                    issuer,
                    serial,
                    names,
                    days,
                )
                write(folder / "certificate.pem", cert.public_bytes(PEM))
                write(folder / "chain.pem", issuer.public_bytes(PEM))
                if key is not None:
                    write(folder / "private.key", key_bytes(key, key_password))
                if role == "client":
                    profile = {
                        "format": 1,
                        "environment": self.environment,
                        "principal": principal_id,
                        "identity_class": identity_class,
                        "certificate": "certificate.pem",
                        "issuer_chain": "chain.pem",
                        "trust_root_sha256": fingerprint(root),
                        "private_key": "private.key" if key is not None else None,
                        "credential_package": "credential.p12" if key is not None else None,
                    }
                    write(
                        folder / "connection.ptc-profile.json",
                        (json.dumps(profile, indent=2) + "\n").encode(),
                    )
                    if key is not None:
                        data = self.export(cert, key, package_password)
                        write(folder / "credential.p12", data)
            from tools import pki_lifecycle

            pki_lifecycle.record_issue(self, cert, issuer, role, principal_id)
        return cert

    def export(self, cert, key, password):
        issuer, root = self.verify(cert, "client")
        profiles.require(key.public_key() == cert.public_key(), "Leaf private key mismatch")
        return pkcs12.serialize_key_and_certificates(
            b"PTC client",
            key,
            cert,
            [issuer, root],
            serialization.BestAvailableEncryption(password_bytes(password)),
        )

    def import_check(self, data, password):
        _, cert, _ = self.read_package(data, password)
        return cert

    def read_package(self, data, password):
        key, cert, chain = pkcs12.load_key_and_certificates(data, password_bytes(password))
        profiles.require(
            key is not None and cert is not None, "Package lacks a private key or leaf"
        )
        issuer, root = self.verify(cert, "client")
        profiles.require(key.public_key() == cert.public_key(), "Leaf private key mismatch")
        profiles.require(
            len(chain) == 2 and set(chain) == {issuer, root},
            "Package must contain exactly the selected issuer and root",
        )
        return key, cert, issuer

    def inventory(self):
        with closing(sqlite3.connect(self.path / "inventory.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT issuer, serial, profile, principal, identity_class "
                "FROM issued ORDER BY rowid"
            ).fetchall()
        authorities = {}
        for role in ("root", "server-ca", "client-ca"):
            path = self.path / f"{role}.pem"
            if path.is_file():
                authorities[role] = summary(certificate(path))
        return {
            "environment": self.environment,
            "authorities": authorities,
            "serial_reservations": [dict(row) for row in rows],
        }


def csr_fingerprint(csr):
    return hashlib.sha256(csr.public_bytes(serialization.Encoding.DER)).hexdigest()


def create_csr(output, password):
    key = new_key()
    subject = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "PTC enrollment")])
    csr = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(key, hashes.SHA256())
    with output_directory(output) as folder:
        write(folder / "private.key", key_bytes(key, password))
        write(folder / "request.csr", csr.public_bytes(PEM))
    return csr
