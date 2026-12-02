"""PTC X.509 certificate profiles and validation."""

import ipaddress
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, SignatureAlgorithmOID

DAYS = {"root": 7300, "server-ca": 1825, "client-ca": 1825, "server": 90, "client": 365}
PURPOSE = {"server": ExtendedKeyUsageOID.SERVER_AUTH, "client": ExtendedKeyUsageOID.CLIENT_AUTH}
CLASSES = ("human", "ai", "service")
PRINCIPAL_URI = "urn:ptc:principal:"
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def public_key(key):
    require(
        isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1),
        "Expected an ECDSA P-256 public key",
    )
    return key


def principal(value):
    identity = UUID(value)
    require(identity.version == 4 and str(identity) == value, "Expected a canonical UUID v4")
    return value


def endpoint(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        name = value.lower()
        require(
            len(name) <= 253
            and all(DNS_LABEL.fullmatch(label) for label in name.split("."))
            and not all(label.isdigit() for label in name.split(".")),
            "Expected an ASCII DNS name or IP address",
        )
        return x509.DNSName(name)
    require("%" not in value, "Scoped IP addresses are unsupported")
    return x509.IPAddress(address)


def subject(environment, role):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"PTC {environment} {role}")])


def extensions(role, key, signer, names):
    ca = role == "root" or role.endswith("-ca")
    path = (1 if role == "root" else 0) if ca else None
    yield x509.BasicConstraints(ca, path), True
    yield (
        x509.KeyUsage(
            digital_signature=not ca,
            content_commitment=False,
            key_encipherment=False,
            data_encipherment=False,
            key_agreement=False,
            key_cert_sign=ca,
            crl_sign=ca,
            encipher_only=False,
            decipher_only=False,
        ),
        True,
    )
    yield x509.SubjectKeyIdentifier.from_public_key(key), False
    yield x509.AuthorityKeyIdentifier.from_issuer_public_key(signer), False
    if role != "root":
        yield x509.ExtendedKeyUsage([PURPOSE[role.removesuffix("-ca")]]), False
    if not ca:
        yield x509.SubjectAlternativeName(names), False


def build_certificate(environment, role, key, signing_key, issuer, serial, names=(), days=None):
    start = now()
    lifetime = DAYS[role] if days is None else days
    require(0 < lifetime <= DAYS[role], "Validity must be positive and within profile maximum")
    end = start + timedelta(days=lifetime)
    issuer_name = subject(environment, role) if issuer is None else issuer.subject
    if issuer is not None:
        require(
            issuer.not_valid_before_utc <= start < issuer.not_valid_after_utc,
            "Issuer is outside its validity period",
        )
        end = min(end, issuer.not_valid_after_utc)
        require(key != issuer.public_key(), "Certificate must use an independent key")
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject(environment, role))
        .issuer_name(issuer_name)
        .public_key(public_key(key))
        .serial_number(serial)
        .not_valid_before(start)
        .not_valid_after(end)
    )
    for extension, critical in extensions(role, key, signing_key.public_key(), names):
        builder = builder.add_extension(extension, critical)
    return builder.sign(signing_key, hashes.SHA256())


def check_certificate(cert, issuer, environment, role):
    require(cert.version == x509.Version.v3, "Expected an X.509 v3 certificate")
    require(
        cert.signature_algorithm_oid == SignatureAlgorithmOID.ECDSA_WITH_SHA256,
        "Expected an ECDSA SHA-256 certificate signature",
    )
    key = public_key(cert.public_key())
    signer = public_key(issuer.public_key())
    require(cert.subject == subject(environment, role), "Unexpected certificate profile subject")
    require(
        cert.not_valid_before_utc <= now() < cert.not_valid_after_utc,
        "Certificate is outside its validity period",
    )
    require(
        issuer.not_valid_before_utc <= cert.not_valid_before_utc
        and cert.not_valid_after_utc <= issuer.not_valid_after_utc,
        "Certificate validity exceeds issuer validity",
    )
    require(
        cert.not_valid_after_utc - cert.not_valid_before_utc <= timedelta(days=DAYS[role]),
        "Certificate exceeds profile maximum validity",
    )
    if role != "root":
        require(key != signer, "Certificate must use an independent key")
    names = []
    if role in PURPOSE:
        names = list(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
        require(names and len(names) == len(set(names)), "Missing or duplicate SAN identities")
        if role == "server":
            require(
                all(
                    isinstance(name, (x509.DNSName, x509.IPAddress))
                    and endpoint(str(name.value)) == name
                    for name in names
                ),
                "Expected canonical DNS or IP SANs",
            )
        else:
            require(
                len(names) == 1
                and isinstance(names[0], x509.UniformResourceIdentifier)
                and names[0].value.startswith(PRINCIPAL_URI),
                "Expected one principal URI SAN",
            )
            principal(names[0].value.removeprefix(PRINCIPAL_URI))
    expected = [
        x509.Extension(value.oid, critical, value)
        for value, critical in extensions(role, key, signer, names)
    ]
    require(
        len(cert.extensions) == len(expected)
        and all(cert.extensions.get_extension_for_oid(ext.oid) == ext for ext in expected),
        "Certificate extensions violate the PTC profile",
    )
    cert.verify_directly_issued_by(issuer)
    return names


def verify_csr(csr):
    key = public_key(csr.public_key())
    require(
        csr.signature_algorithm_oid == SignatureAlgorithmOID.ECDSA_WITH_SHA256
        and csr.is_signature_valid,
        "CSR signature or algorithm is invalid",
    )
    require(not csr.extensions, "PTC enrollment CSRs must have no requested extensions")
    return key
