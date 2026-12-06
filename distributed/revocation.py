"""Direct-issuer complete CRLs with a durable anti-rollback checkpoint."""

import json
import logging
import os
import sqlite3
import stat
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from threading import Lock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import SignatureAlgorithmOID

from .database import PersistentConnection
from .telemetry import lifecycle_event

LOG = logging.getLogger(__name__)
MAX_CRL_AGE = timedelta(hours=24)
MAX_CRL_BYTES = 4 * 1024 * 1024
POLL = 0.5


class LifecycleError(ValueError):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def require(condition, reason):
    if not condition:
        raise LifecycleError(reason)


class RevocationState:
    def __init__(
        self, source, state, issuer, environment, refresh=60, *, service=None, persistent=False
    ):
        require(1 <= refresh <= 60, "invalid_crl_refresh")
        self.source = source
        self.service = service
        self.state = state
        self.issuer = issuer
        self.environment = environment
        self.pin = issuer.fingerprint(hashes.SHA256()).hex()
        self.refresh = refresh
        self.next_poll = 0.0
        self.current = None
        self.maximum_time = 0
        self.error = None
        self.lock = Lock()
        self.recorded_time = 0
        require(source.resolve() != state.resolve(), "crl_source_and_checkpoint_must_differ")
        parent = state.parent.stat()
        require(
            parent.st_uid == os.getuid() and not parent.st_mode & 0o077,
            "crl_checkpoint_directory_must_be_owner_only",
        )
        try:
            fd = os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        info = state.lstat()
        require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "crl_checkpoint_must_be_owner_only",
        )
        self.database = PersistentConnection(self.state, self.connect) if persistent else None
        try:
            with self.database_scope() as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS checkpoint (
                           environment TEXT, issuer TEXT, der BLOB NOT NULL, seen INTEGER NOT NULL,
                           PRIMARY KEY (environment, issuer))""")
                db.execute("CREATE TABLE IF NOT EXISTS lifecycle_events (event TEXT NOT NULL)")
                db.execute("""CREATE TABLE IF NOT EXISTS issuer_selection (
                            environment TEXT, branch TEXT, issuer TEXT,
                            PRIMARY KEY(environment, branch))""")
            self.check()
        except BaseException:
            self.close()
            raise

    def database_scope(self):
        return self.database.use() if self.database is not None else closing(self.connect())

    def close(self):
        if self.database is not None:
            self.database.close()

    def connect(self):
        return sqlite3.connect(self.state.as_uri() + "?mode=rw", uri=True, timeout=0.25)

    def event(self, db, event, reason, number=None, **details):
        entry = json.dumps(
            dict(
                timestamp=utcnow().isoformat(),
                event=event,
                issuer=self.pin,
                environment=self.environment,
                outcome="denied" if event.endswith("rejected") else "allowed",
                reason=reason,
                number=number,
                **details,
            )
        )
        db.execute("INSERT INTO lifecycle_events VALUES (?)", (entry,))
        LOG.info("%s", entry)
        if self.service:
            lifecycle_event(json.loads(entry), self.service)

    def parse(self, crl):
        try:
            require(
                self.issuer.extensions.get_extension_for_class(x509.KeyUsage).value.crl_sign,
                "issuer_lacks_crl_sign",
            )
            require(
                crl.issuer == self.issuer.subject
                and crl.signature_algorithm_oid == SignatureAlgorithmOID.ECDSA_WITH_SHA256
                and crl.is_signature_valid(self.issuer.public_key()),
                "invalid_crl_issuer_or_signature",
            )
            number = crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
            aki = crl.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier).value
            require(
                aki == x509.AuthorityKeyIdentifier.from_issuer_public_key(self.issuer.public_key()),
                "crl_authority_key_mismatch",
            )
            require(
                number > 0
                and len(crl.extensions) == 2
                and not any(ext.critical for ext in crl.extensions),
                "invalid_complete_crl_profile",
            )
            start, end = crl.last_update_utc, crl.next_update_utc
            require(
                end is not None
                and timedelta(0) < end - start <= MAX_CRL_AGE
                and self.issuer.not_valid_before_utc
                <= start
                < end
                <= self.issuer.not_valid_after_utc,
                "invalid_crl_window",
            )
            revoked = set()
            for entry in crl:
                require(
                    entry.serial_number not in revoked
                    and entry.revocation_date_utc <= start
                    and all(
                        isinstance(ext.value, x509.CRLReason)
                        and not ext.critical
                        and ext.value.reason
                        not in (x509.ReasonFlags.remove_from_crl, x509.ReasonFlags.certificate_hold)
                        for ext in entry.extensions
                    ),
                    "invalid_crl_entry",
                )
                revoked.add(entry.serial_number)
            der = crl.public_bytes(serialization.Encoding.DER)
            return number, start, end, revoked, der
        except (x509.ExtensionNotFound, x509.DuplicateExtension, ValueError) as error:
            if isinstance(error, LifecycleError):
                raise
            raise LifecycleError("malformed_crl") from error

    def reload(self, now):
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            key = (self.environment, self.pin)
            row = db.execute(
                "SELECT der, seen FROM checkpoint WHERE environment=? AND issuer=?", key
            ).fetchone()
            previous = self.parse(x509.load_der_x509_crl(row[0])) if row else None
            seen = db.execute(
                "SELECT MAX(seen) FROM checkpoint WHERE environment=?", (self.environment,)
            ).fetchone()[0]
            if seen is not None:
                require(int(now.timestamp()) >= seen, "trusted_clock_rollback")
                self.maximum_time = max(self.maximum_time, seen)
            current = previous
            try:
                with self.source.open("rb") as stream:
                    data = stream.read(MAX_CRL_BYTES + 1)
                require(len(data) <= MAX_CRL_BYTES, "crl_size_limit")
                candidate = self.parse(x509.load_pem_x509_crl(data))
                number, start, end, revoked, der = candidate
                require(start <= now < end, "crl_not_current")
                if previous:
                    old, old_start, _, old_revoked, old_der = previous
                    require(
                        number >= old and start >= old_start and (number != old or der == old_der),
                        "crl_rollback",
                    )
                    require(old_revoked <= revoked, "crl_drops_permanent_revocations")
                current = candidate
                if not previous or number > previous[0]:
                    db.execute(
                        "INSERT OR REPLACE INTO checkpoint VALUES (?,?,?,?)",
                        (*key, der, int(now.timestamp())),
                    )
                    self.event(db, "crl_accepted", "verified", number)
                self.error = None
            except (OSError, ValueError) as error:
                self.error = (
                    str(error) if isinstance(error, LifecycleError) else "missing_or_malformed_crl"
                )
                self.event(db, "crl_update_rejected", self.error)
            if current is not None:
                if current[1] <= now < current[2]:
                    branch = self.issuer.subject.rfc4514_string()
                    selection = db.execute(
                        "SELECT issuer FROM issuer_selection WHERE environment=? AND branch=?",
                        (self.environment, branch),
                    ).fetchone()
                    previous_pin = selection[0] if selection else None
                    if previous_pin != self.pin:
                        db.execute(
                            "INSERT OR REPLACE INTO issuer_selection VALUES (?,?,?)",
                            (self.environment, branch, self.pin),
                        )
                        self.event(
                            db,
                            "issuer_trust_selected",
                            "configured_fingerprint",
                            previous_issuer=previous_pin,
                        )
                db.execute(
                    "UPDATE checkpoint SET seen=? WHERE environment=? AND issuer=?",
                    (int(now.timestamp()), *key),
                )
        self.current = current

    def record_peer_rejection(self, credential, reason, *, session=None, world=None):
        try:
            with self.database_scope() as db, db:
                self.event(
                    db,
                    "credential_lifecycle_rejected",
                    reason,
                    credential=credential.fingerprint,
                    principal=credential.principal,
                    session=session,
                    world=world,
                )
        except sqlite3.Error:
            LOG.error("Could not persist credential lifecycle rejection: %s", reason)

    def check(self, credential=None):
        with self.lock:
            self._check(credential)

    def _check(self, credential):
        now = utcnow()
        seconds = int(now.timestamp())
        require(seconds >= self.maximum_time, "trusted_clock_rollback")
        self.maximum_time = seconds
        tick = time.monotonic()
        if tick >= self.next_poll:
            try:
                self.reload(now)
            except LifecycleError:
                raise
            except (OSError, sqlite3.Error, ValueError) as error:
                raise LifecycleError("lifecycle_checkpoint_unavailable") from error
            self.next_poll = tick + self.refresh
            self.recorded_time = seconds
        elif self.current is not None and seconds > self.recorded_time:
            try:
                with self.database_scope() as db, db:
                    db.execute(
                        "UPDATE checkpoint SET seen=MAX(seen,?) WHERE environment=? AND issuer=?",
                        (seconds, self.environment, self.pin),
                    )
            except sqlite3.Error as error:
                raise LifecycleError("lifecycle_checkpoint_unavailable") from error
            self.recorded_time = seconds
        require(self.current is not None, self.error or "missing_crl")
        _, start, end, revoked, _ = self.current
        require(start <= now < end, "crl_stale")
        if credential is not None:
            require(credential.not_before <= now < credential.not_after, "credential_expired")
            require(
                self.issuer.not_valid_before_utc <= now < self.issuer.not_valid_after_utc,
                "issuer_expired",
            )
            require(credential.serial not in revoked, "certificate_revoked")
