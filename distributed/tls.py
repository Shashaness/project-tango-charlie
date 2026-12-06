"""Fail-closed runtime TLS policy for Python SSL connections."""

import hashlib
import ipaddress
import json
import os
import re
import sqlite3
import ssl
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, SignatureAlgorithmOID

from .revocation import LifecycleError, RevocationState

HANDSHAKE_TIMEOUT = 5.0
SHUTDOWN_TIMEOUT = 1.0
PRINCIPAL_URI = "urn:ptc:principal:"
ENVIRONMENTS = ("local", "development", "production")
PEM_CERTIFICATE = re.compile(
    r"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+?-----END CERTIFICATE-----"
)
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class TLSError(ValueError):
    """A runtime TLS configuration or peer policy error."""


@dataclass(frozen=True)
class Credential:
    fingerprint: str
    issuer: str
    issuer_fingerprint: str
    principal: str | None
    serial: int | None = None
    not_before: datetime | None = None
    not_after: datetime | None = None


def require(condition, message):
    if not condition:
        raise TLSError(message)


def private_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    stream = os.fdopen(fd, "rb")
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        stream.close()
        raise TLSError("Private key and password files must be owner-only regular files")
    return stream


def password_from(path):
    if path is None:
        raise TLSError("Encrypted private key requires a configured password file")
    with private_file(path) as stream:
        value = stream.read(1027).removesuffix(b"\n").removesuffix(b"\r")
    require(
        bool(value) and len(value) <= 1024 and b"\x00" not in value,
        "Invalid private-key password file",
    )
    return value


def endpoint_name(value):
    try:
        ipaddress.ip_address(value)
    except ValueError:
        require(
            len(value) <= 253
            and all(DNS_LABEL.fullmatch(label) for label in value.lower().split("."))
            and not all(label.isdigit() for label in value.split(".")),
            "Invalid DNS or IP server identity",
        )
    require("%" not in value, "Scoped IP server identities are unsupported")
    return value


@dataclass(frozen=True)
class RuntimeTLS:
    context: ssl.SSLContext
    environment: str
    issuer_fingerprint: str
    issuer: str
    server_name: str | None
    lifecycle: RevocationState

    @classmethod
    def load(cls, path, *, server, persistent=False):
        require(
            hasattr(ssl.SSLObject, "get_verified_chain") and ssl.HAS_TLSv1_3,
            "Runtime TLS requires Python 3.13+ with TLS 1.3 and verified-chain support",
        )
        try:
            path = Path(path)
            values = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            raise TLSError("Cannot read TLS configuration JSON") from error
        required = {
            "environment",
            "certificate_chain",
            "private_key",
            "peer_issuer",
            "peer_issuer_sha256",
            "peer_crl",
            "crl_checkpoint",
        }
        if not server:
            required.add("server_name")
        require(
            isinstance(values, dict)
            and required <= values.keys()
            and values.keys() <= required | {"password_file", "crl_refresh_seconds"}
            and all(isinstance(value, str) and value for value in values.values()),
            "Invalid runtime TLS fields",
        )
        environment = values["environment"]
        require(environment in ENVIRONMENTS, "Unknown TLS trust environment")
        expected_name = None if server else endpoint_name(values["server_name"])
        issuer_pin = values["peer_issuer_sha256"]
        require(
            re.fullmatch(r"[a-f0-9]{64}", issuer_pin), "Invalid peer issuer SHA-256 fingerprint"
        )
        issuer_name = f"PTC {environment} {'client' if server else 'server'}-ca"

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
        context.verify_mode = ssl.CERT_REQUIRED
        context.hostname_checks_common_name = False
        context.verify_flags |= ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN
        if server:
            context.num_tickets = 0

        try:
            issuer_pem = (path.parent / values["peer_issuer"]).read_text(encoding="ascii").strip()
            require(PEM_CERTIFICATE.fullmatch(issuer_pem), "Configure exactly one peer issuing CA")
            issuer_der = ssl.PEM_cert_to_DER_cert(issuer_pem)
            require(
                hashlib.sha256(issuer_der).hexdigest() == issuer_pin,
                "Peer issuer certificate does not match the configured fingerprint",
            )
            context.load_verify_locations(cadata=issuer_pem)
            anchors = context.get_ca_certs()
            require(
                len(anchors) == 1
                and anchors[0]["subject"] == ((("commonName", issuer_name),),)
                and anchors[0]["issuer"] == ((("commonName", f"PTC {environment} root"),),),
                "Peer trust anchor must be the selected environment's issuing branch",
            )
        except (OSError, UnicodeError) as error:
            raise TLSError("Cannot load the configured peer issuing CA") from error

        chain_path = path.parent / values["certificate_chain"]
        private_key = path.parent / values["private_key"]
        password_path = path.parent / values["password_file"] if "password_file" in values else None
        try:
            chain_text = chain_path.read_text(encoding="ascii")
            require(
                len(PEM_CERTIFICATE.findall(chain_text)) == 2
                and not PEM_CERTIFICATE.sub("", chain_text).strip(),
                "Local chain must contain one leaf and one issuing certificate",
            )
            with private_file(private_key):
                context.load_cert_chain(
                    chain_path,
                    private_key,
                    password=lambda: password_from(password_path),
                )
        except (OSError, UnicodeError) as error:
            raise TLSError("Cannot load local certificate chain or matching private key") from error
        try:
            lifecycle = RevocationState(
                path.parent / values["peer_crl"],
                (path.parent / values["crl_checkpoint"]).absolute(),
                x509.load_der_x509_certificate(issuer_der),
                environment,
                int(values.get("crl_refresh_seconds", "60")),
                service="ptc-server" if server else "ptc-client",
                persistent=persistent,
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            raise TLSError(f"Cannot load peer lifecycle state: {error}") from error
        return cls(context, environment, issuer_pin, issuer_name, expected_name, lifecycle)

    def peer(self, writer, *, client):
        connection = writer.get_extra_info("ssl_object")
        require(
            connection is not None and connection.version() == "TLSv1.3",
            "Required TLS 1.3 transport is missing",
        )
        chain = connection.get_verified_chain()
        require(
            chain
            and len(chain) == 2
            and hashlib.sha256(chain[1]).hexdigest() == self.issuer_fingerprint,
            "Peer certificate must chain directly to the configured issuer",
        )
        principal = verify_leaf_profile(chain[0], client=client)
        leaf = x509.load_der_x509_certificate(chain[0])
        credential = Credential(
            hashlib.sha256(chain[0]).hexdigest(),
            self.issuer,
            self.issuer_fingerprint,
            principal,
            leaf.serial_number,
            leaf.not_valid_before_utc,
            leaf.not_valid_after_utc,
        )
        try:
            self.lifecycle.check(credential)
        except LifecycleError as error:
            error.credential = credential
            raise
        return credential


def verify_leaf_profile(der, *, client):
    purpose = ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH
    role = "client" if client else "server"
    try:
        leaf = x509.load_der_x509_certificate(der)
        extensions = leaf.extensions
        names = list(extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
        key = leaf.public_key()
        eku = extensions.get_extension_for_class(x509.ExtendedKeyUsage)
        constraints = extensions.get_extension_for_class(x509.BasicConstraints)
        usage = extensions.get_extension_for_class(x509.KeyUsage)
    except x509.ExtensionNotFound as error:
        raise TLSError(
            f"Missing required peer certificate extension: {error.oid.dotted_string}"
        ) from error
    except (
        ValueError,
        UnsupportedAlgorithm,
        x509.DuplicateExtension,
        x509.InvalidVersion,
        x509.UnsupportedGeneralNameType,
    ) as error:
        raise TLSError("Cannot inspect verified peer certificate extensions") from error

    require(
        leaf.version == x509.Version.v3
        and leaf.signature_algorithm_oid == SignatureAlgorithmOID.ECDSA_WITH_SHA256
        and isinstance(key, ec.EllipticCurvePublicKey)
        and isinstance(key.curve, ec.SECP256R1),
        "Peer certificate requires X.509 v3, ECDSA P-256 and a SHA-256 ECDSA signature",
    )
    require(list(eku.value) == [purpose], f"Peer certificate must specify only TLS {role} EKU")
    require(
        constraints.critical and constraints.value == x509.BasicConstraints(False, None),
        "Peer certificate requires critical end-entity Basic Constraints",
    )
    require(
        usage.critical
        and usage.value
        == x509.KeyUsage(
            digital_signature=True,
            content_commitment=False,
            key_encipherment=False,
            data_encipherment=False,
            key_agreement=False,
            key_cert_sign=False,
            crl_sign=False,
            encipher_only=False,
            decipher_only=False,
        ),
        "Peer certificate requires critical digital-signature-only Key Usage",
    )

    if not client:
        require(
            bool(names) and all(isinstance(name, (x509.DNSName, x509.IPAddress)) for name in names),
            "Server certificate requires DNS or IP SANs",
        )
        for name in names:
            endpoint_name(str(name.value))
        return None

    require(
        len(names) == 1
        and isinstance(names[0], x509.UniformResourceIdentifier)
        and names[0].value.startswith(PRINCIPAL_URI),
        "Client certificate requires exactly one PTC principal URI SAN",
    )
    principal = names[0].value.removeprefix(PRINCIPAL_URI)
    try:
        identity = UUID(principal)
    except ValueError as error:
        raise TLSError("Malformed client principal URI SAN") from error
    require(
        identity.version == 4 and str(identity) == principal,
        "Client certificate principal must be a canonical UUID v4",
    )
    return principal


def unique_fields(pairs):
    values = dict(pairs)
    require(len(values) == len(pairs), "Duplicate TLS configuration field")
    return values
