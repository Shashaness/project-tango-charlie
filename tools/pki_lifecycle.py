"""Transactional issuer lifecycle inventory and signed complete CRL publication."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from distributed.revocation import utcnow
from tools import pki_profiles as profiles
from tools import pki_store as pki

REASONS = {
    reason.name: reason
    for reason in x509.ReasonFlags
    if reason not in (x509.ReasonFlags.remove_from_crl, x509.ReasonFlags.certificate_hold)
}


def build_crl(issuer, key, number, entries=(), *, seconds=86400, now=None):
    start = (now or utcnow()).replace(microsecond=0)
    profiles.require(1 <= seconds <= 86400 and number >= 1, "invalid_crl_parameters")
    stop = min(start + timedelta(seconds=seconds), issuer.not_valid_after_utc)
    profiles.require(issuer.not_valid_before_utc <= start < stop, "issuer_not_current")
    builder = (
        x509.CertificateRevocationListBuilder()
        .issuer_name(issuer.subject)
        .last_update(start)
        .next_update(stop)
        .add_extension(x509.CRLNumber(number), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer.public_key()), critical=False
        )
    )
    for serial, when, reason in entries:
        entry = (
            x509.RevokedCertificateBuilder()
            .serial_number(serial)
            .revocation_date(when)
            .add_extension(x509.CRLReason(reason), critical=False)
            .build()
        )
        builder = builder.add_revoked_certificate(entry)
    return builder.sign(key, hashes.SHA256())


@contextmanager
def inventory(store):
    with closing(sqlite3.connect(store.path / "inventory.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS leaf_records (
                    fingerprint TEXT PRIMARY KEY, issuer TEXT, serial TEXT, expires TEXT,
                    principal TEXT, purpose TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS revocations (
                    issuer TEXT, serial TEXT, fingerprint TEXT, at TEXT, reason TEXT,
                    PRIMARY KEY (issuer,serial))""")
        db.execute("""CREATE TABLE IF NOT EXISTS crls (
                    issuer TEXT PRIMARY KEY, number INTEGER NOT NULL, data BLOB NOT NULL)""")
        db.execute("CREATE TABLE IF NOT EXISTS lifecycle_events (event TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS retirements (
                    issuer TEXT, serial TEXT, fingerprint TEXT, principal TEXT, due TEXT,
                    PRIMARY KEY (issuer, serial))""")
        yield db


def event(store, db, kind, **values):
    db.execute(
        "INSERT INTO lifecycle_events VALUES (?)",
        (
            json.dumps(
                dict(
                    timestamp=profiles.now().isoformat(),
                    environment=store.environment,
                    event=kind,
                    outcome="allowed",
                    actor=f"os-uid:{os.getuid()}",
                    **values,
                )
            ),
        ),
    )


def record_issue(store, cert, issuer, role, principal):
    with inventory(store) as db:
        db.execute(
            "INSERT INTO leaf_records VALUES (?,?,?,?,?,?)",
            (
                pki.fingerprint(cert),
                pki.fingerprint(issuer),
                format(cert.serial_number, "x"),
                cert.not_valid_after_utc.isoformat(),
                principal,
                role,
            ),
        )
        event(
            store,
            db,
            "certificate_issued",
            credential=pki.fingerprint(cert),
            issuer=pki.fingerprint(issuer),
            principal=principal,
        )


def identify(store, cert, role, db):
    issuer = store.authority(f"{role}-ca")
    cert.verify_directly_issued_by(issuer)
    pin, serial = pki.fingerprint(issuer), format(cert.serial_number, "x")
    row = db.execute(
        "SELECT principal, identity_class FROM issued WHERE issuer=? AND serial=? AND profile=?",
        (pin, serial, role),
    ).fetchone()
    profiles.require(row is not None, "Certificate was not issued from this inventory")
    return issuer, pin, serial, row


def revoke(store, cert, role, reason, *, retired=False):
    with inventory(store) as db:
        _, pin, serial, (principal, _) = identify(store, cert, role, db)
        changed = db.execute(
            "INSERT OR IGNORE INTO revocations VALUES (?,?,?,?,?)",
            (
                pin,
                serial,
                pki.fingerprint(cert),
                profiles.now().isoformat(),
                reason.name,
            ),
        )
        if changed.rowcount:
            event(
                store,
                db,
                "certificate_retired" if retired else "certificate_revoked",
                issuer=pin,
                credential=pki.fingerprint(cert),
                principal=principal,
                reason=reason.name,
            )


def renew(
    store,
    cert,
    role,
    output,
    issuer_key,
    issuer_password,
    *,
    key_password,
    package_password=None,
    days=None,
    overlap_seconds=3600,
):
    profiles.require(1 <= overlap_seconds <= 86400, "Overlap must be 1 to 86400 seconds")
    due = min(profiles.now() + timedelta(seconds=overlap_seconds), cert.not_valid_after_utc)
    with inventory(store) as db:
        issuer, pin, serial, (principal, identity_class) = identify(store, cert, role, db)
        profiles.require(
            not db.execute(
                "SELECT 1 FROM revocations WHERE issuer=? AND serial=?", (pin, serial)
            ).fetchone(),
            "Revoked credentials require a separate approved enrollment",
        )
    ends = ()
    if role == "server":
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ends = tuple(str(name.value) for name in san)
    replacement = store.issue(
        role,
        output,
        issuer_key,
        issuer_password,
        approved=True,
        endpoints=ends,
        principal_id=principal,
        identity_class=identity_class,
        key_password=key_password,
        package_password=package_password,
        days=days,
    )
    with inventory(store) as db:
        db.execute(
            """INSERT INTO retirements VALUES (?,?,?,?,?)
                   ON CONFLICT(issuer,serial) DO UPDATE SET due=MIN(due,excluded.due)""",
            (pin, serial, pki.fingerprint(cert), principal, due.isoformat()),
        )
        event(
            store,
            db,
            "certificate_renewed",
            issuer=pki.fingerprint(issuer),
            principal=principal,
            previous=pki.fingerprint(cert),
            credential=pki.fingerprint(replacement),
            reason="approved_overlap",
            overlap_until=due.isoformat(),
        )
    return replacement


def publish(store, role, key_path, password, output, seconds):
    issuer = store.authority(f"{role}-ca")
    signer = pki.read_key(key_path, password)
    profiles.require(signer.public_key() == issuer.public_key(), "CRL signing key mismatch")
    pin = pki.fingerprint(issuer)
    output = pki.external(output)
    pki.private_directory(output.parent)
    if output.exists():
        existing = x509.load_pem_x509_crl(output.read_bytes())
        profiles.require(
            existing.issuer == issuer.subject and existing.is_signature_valid(issuer.public_key()),
            "Use a separate publication path for this issuer",
        )
    with inventory(store) as db:
        publication_time = profiles.now()
        row = db.execute("SELECT number FROM crls WHERE issuer=?", (pin,)).fetchone()
        number = row[0] + 1 if row else 1
        due = db.execute(
            "SELECT serial,fingerprint,principal,due FROM retirements WHERE issuer=? AND due<=?",
            (pin, publication_time.isoformat()),
        ).fetchall()
        for serial, fingerprint, principal, deadline in due:
            changed = db.execute(
                "INSERT OR IGNORE INTO revocations VALUES (?,?,?,?,?)",
                (pin, serial, fingerprint, deadline, "cessation_of_operation"),
            )
            if changed.rowcount:
                event(
                    store,
                    db,
                    "certificate_retired",
                    issuer=pin,
                    principal=principal,
                    credential=fingerprint,
                    reason="approved_overlap_elapsed",
                )
            db.execute("DELETE FROM retirements WHERE issuer=? AND serial=?", (pin, serial))
        entries = [
            (int(serial, 16), datetime.fromisoformat(at), REASONS[reason])
            for serial, at, reason in db.execute(
                "SELECT serial,at,reason FROM revocations WHERE issuer=? ORDER BY serial", (pin,)
            )
        ]
        crl = build_crl(issuer, signer, number, entries, seconds=seconds, now=publication_time)
        db.execute(
            "INSERT OR REPLACE INTO crls VALUES (?,?,?)", (pin, number, crl.public_bytes(pki.PEM))
        )
        event(store, db, "crl_generated", issuer=pin, number=number, reason="complete_crl")
    # Re-read committed state under the same writer lock, preventing concurrent stale publication.
    with inventory(store) as db:
        data = db.execute("SELECT data FROM crls WHERE issuer=?", (pin,)).fetchone()[0]
        with TemporaryDirectory(dir=output.parent) as directory:
            staged = Path(directory) / "crl.pem"
            pki.write(staged, data)
            os.replace(staged, output)
    return crl_summary(x509.load_pem_x509_crl(data))


def crl_summary(crl):
    return {
        "issuer": crl.issuer.rfc4514_string(),
        "number": crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number,
        "this_update": crl.last_update_utc.isoformat(),
        "next_update": crl.next_update_utc.isoformat(),
        "entries": [
            dict(
                serial=format(entry.serial_number, "x"),
                revoked_at=entry.revocation_date_utc.isoformat(),
                reason=entry.extensions.get_extension_for_class(x509.CRLReason).value.reason.name,
            )
            for entry in crl
        ],
    }


def upcoming(store, days):
    profiles.require(days >= 0, "Invalid reporting window")
    deadline = (profiles.now() + timedelta(days=days)).isoformat()
    with inventory(store) as db:
        db.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in db.execute(
                "SELECT * FROM leaf_records WHERE expires<=? ORDER BY expires", (deadline,)
            )
        ]
