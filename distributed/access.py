"""Environment-scoped principal, credential, authorization and accounting store."""

import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from .characters import load_characters, uuid_v4
from .database import PersistentConnection

ROLES = {
    "human": {"player", "administrator"},
    "ai": {"ai_actor"},
    "service": {"observer", "service"},
    "simulation": {"simulation_node"},
}
WORLD_ROLES = {"player", "ai_actor", "observer"}
CONTROL_ROLES = {"player", "ai_actor"}
CANON = {
    "shawn": ("human", "player", "CHAR-000"),
    "ai.elias": ("ai", "ai_actor", "NPC-001"),
    "ai.lena": ("ai", "ai_actor", "NPC-002"),
    "ai.marcus": ("ai", "ai_actor", "NPC-003"),
    "ai.amara": ("ai", "ai_actor", "NPC-004"),
    "ai.tomas": ("ai", "ai_actor", "NPC-005"),
    "ai.nora": ("ai", "ai_actor", "NPC-006"),
}
SCHEMA = """
CREATE TABLE settings (environment TEXT NOT NULL);
CREATE TABLE principals (
    id TEXT PRIMARY KEY, alias TEXT NOT NULL UNIQUE, class TEXT NOT NULL,
    role TEXT NOT NULL, enabled INTEGER NOT NULL
);
CREATE TABLE credentials (
    fingerprint TEXT PRIMARY KEY, issuer TEXT NOT NULL,
    principal TEXT NOT NULL REFERENCES principals(id)
);
CREATE TABLE worlds (
    principal TEXT REFERENCES principals(id), world TEXT, PRIMARY KEY (principal, world)
);
CREATE TABLE controllers (
    principal TEXT PRIMARY KEY REFERENCES principals(id), character TEXT NOT NULL
);
CREATE TABLE accounting (id INTEGER PRIMARY KEY, event TEXT NOT NULL);
PRAGMA user_version = 1;
"""


class Denied(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def require(condition, reason):
    if not condition:
        raise Denied(reason)


def check_path(path):
    path = Path(path).expanduser().absolute()
    root = Path(__file__).resolve().parents[1]
    require(not path.resolve().is_relative_to(root), "store_must_be_outside_checkout")
    parent = path.parent.stat()
    require(
        parent.st_uid == os.getuid() and not parent.st_mode & 0o077,
        "store_directory_must_be_owner_only",
    )
    return path


class AccessStore:
    def __init__(
        self,
        path,
        environment,
        *,
        approve_production=False,
        persistent=False,
        runtime_security=False,
    ):
        if runtime_security and not persistent:
            raise ValueError("Runtime security requires a persistent identity connection")
        self.path = check_path(path)
        info = self.path.lstat()
        require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "store_must_be_owner_only",
        )
        self.environment = environment
        self.approve_production = approve_production
        self.characters = load_characters()
        self.database = PersistentConnection(self.path, self.connect) if persistent else None
        self.security_generation = None
        self.cached_binding = (
            lru_cache(maxsize=256)(self.read_binding) if runtime_security else None
        )
        self.cached_grant = lru_cache(maxsize=256)(self.read_grant) if runtime_security else None
        try:
            with self.database_scope() as db:
                require(
                    db.execute("PRAGMA user_version").fetchone()[0] in (1, 2),
                    "unsupported_identity_store",
                )
                row = db.execute("SELECT environment FROM settings").fetchone()
                require(row is not None and row[0] == environment, "identity_environment_mismatch")
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
                        db.execute("""CREATE TABLE IF NOT EXISTS credential_status (
                                   fingerprint TEXT PRIMARY KEY REFERENCES credentials(fingerprint),
                                   status TEXT NOT NULL)""")
                        db.execute("""CREATE TABLE IF NOT EXISTS withdrawals (
                                   principal TEXT, scope TEXT, target TEXT,
                                   PRIMARY KEY(principal, scope, target))""")
                        db.execute(
                            "CREATE TABLE IF NOT EXISTS invalid_grants (id TEXT PRIMARY KEY)"
                        )
                        db.execute("PRAGMA user_version=2")
        except BaseException:
            self.close()
            raise

    def database_scope(self):
        return self.database.use() if self.database is not None else closing(self.connect())

    def close(self):
        self.clear_security_context()
        if self.database is not None:
            self.database.close()

    def clear_security_context(self):
        if self.cached_binding is not None:
            self.cached_binding.cache_clear()
            self.cached_grant.cache_clear()
            self.security_generation = None

    def refresh_security_generation(self, db):
        # data_version observes commits on other handles. total_changes also
        # invalidates after local writes, including rolled-back writes.
        with closing(db.execute("PRAGMA main.data_version")) as cursor:
            generation = cursor.fetchone()[0], db.total_changes
        if generation != self.security_generation:
            self.clear_security_context()
            self.security_generation = generation

    @staticmethod
    def initialize(path, environment, *, approve_production=False):
        require(environment in {"local", "development", "production"}, "unknown_environment")
        require(environment != "production" or approve_production, "production_approval_required")
        path = check_path(path)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO settings VALUES (?)", (environment,))
        except BaseException:
            path.unlink()
            raise
        return AccessStore(path, environment, approve_production=approve_production)

    def connect(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0.25)
        try:
            db.execute("PRAGMA foreign_keys = ON").close()
        except BaseException:
            db.close()
            raise
        return db

    @staticmethod
    def write_event(db, encoded):
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        maximum = 64 * 1024 * 1024 // page_size
        if db.execute(f"PRAGMA max_page_count={maximum}").fetchone()[0] > maximum:
            raise sqlite3.OperationalError("Accounting store exceeds configured quota")
        db.execute("INSERT INTO accounting(event) VALUES (?)", (encoded,))

    def event(
        self,
        event,
        outcome,
        reason,
        *,
        principal=None,
        character=None,
        credential=None,
        session=None,
        actor=None,
        world=None,
        instance=None,
        grant=None,
        object_id=None,
        epoch=None,
        db=None,
    ):
        row = dict(
            timestamp=datetime.now(timezone.utc).isoformat(),
            event=event,
            environment=self.environment,
            outcome=outcome,
            reason=reason,
            principal=principal,
            character=character,
            credential=credential,
            session=session,
            actor=actor,
            world=world,
            world_instance=instance,
            grant=grant,
            object=object_id,
            epoch=epoch,
        )
        encoded = json.dumps(row, separators=(",", ":"))
        if db is None:
            with self.database_scope() as connection, connection:
                self.write_event(connection, encoded)
        else:
            self.write_event(db, encoded)

    def events(self):
        with self.database_scope() as db:
            return [
                json.loads(event)
                for (event,) in db.execute("SELECT event FROM accounting ORDER BY id")
            ]

    def admin(self):
        require(
            self.environment != "production" or self.approve_production,
            "production_approval_required",
        )
        return f"os-uid:{os.getuid()}"

    def provision(
        self,
        alias,
        identity_class,
        role,
        world=None,
        *,
        principal=None,
        character=None,
        bootstrap=False,
    ):
        actor = self.admin()
        require(bool(re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", alias)), "invalid_alias")
        require(role in ROLES.get(identity_class, set()), "invalid_class_role")
        require(
            world is None
            or (role in WORLD_ROLES and bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", world))),
            "invalid_world_grant",
        )
        if principal is not None:
            require(
                uuid_v4(principal) and principal not in {c.id for c in self.characters.values()},
                "invalid_principal_uuid",
            )
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id, class, role FROM principals WHERE alias=?", (alias,)
            ).fetchone()
            if row:
                require(
                    row[1:] == (identity_class, role)
                    and (principal is None or principal == row[0]),
                    "principal_conflict",
                )
                principal = row[0]
            else:
                principal = principal or str(uuid4())
                db.execute(
                    "INSERT INTO principals VALUES (?,?,?,?,1)",
                    (principal, alias, identity_class, role),
                )
                self.event(
                    "principal_provisioned",
                    "allowed",
                    "explicit_provision",
                    principal=principal,
                    actor=actor,
                    db=db,
                )
            if world is not None and not (
                bootstrap and self.withdrawn(db, principal, "world", world)
            ):
                changed = db.execute(
                    "INSERT OR IGNORE INTO worlds VALUES (?,?)", (principal, world)
                )
                if changed.rowcount:
                    self.event(
                        "world_access_assigned",
                        "allowed",
                        "explicit_world_grant",
                        principal=principal,
                        actor=actor,
                        world=world,
                        db=db,
                    )
            if character is not None and not (
                bootstrap and self.withdrawn(db, principal, "character", "")
            ):
                self._assign(db, principal, identity_class, role, character, actor)
        return principal

    def bootstrap(self, world):
        require(self.environment == "development", "development_bootstrap_only")
        return {
            alias: self.provision(alias, kind, role, world, character=code, bootstrap=True)
            for alias, (kind, role, code) in CANON.items()
        }

    def _assign(self, db, principal, identity_class, role, code, actor):
        character = self.characters.get(code)
        require(
            character and role in CONTROL_ROLES and character.kind == identity_class,
            "ineligible_character_assignment",
        )
        row = db.execute(
            "SELECT character FROM controllers WHERE principal=?", (principal,)
        ).fetchone()
        if row:
            require(row[0] == character.id, "remove_existing_assignment_first")
            return
        db.execute("INSERT INTO controllers VALUES (?,?)", (principal, character.id))
        self.event(
            "character_control_assigned",
            "allowed",
            "explicit_assignment",
            actor=actor,
            principal=principal,
            character=character.id,
            db=db,
        )

    def assign(self, principal, code):
        actor = self.admin()
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT class, role FROM principals WHERE id=?", (principal,)
            ).fetchone()
            require(row is not None, "unknown_principal")
            self._assign(db, principal, *row, code, actor)

    def remove(self, principal):
        actor = self.admin()
        with self.database_scope() as db, db:
            row = db.execute(
                "DELETE FROM controllers WHERE principal=? RETURNING character", (principal,)
            ).fetchone()
            if row:
                db.execute(
                    "INSERT OR IGNORE INTO withdrawals VALUES (?,?,?)", (principal, "character", "")
                )
                self.event(
                    "character_control_removed",
                    "allowed",
                    "explicit_removal",
                    actor=actor,
                    principal=principal,
                    character=row[0],
                    db=db,
                )

    @staticmethod
    def withdrawn(db, principal, scope, target):
        return (
            db.execute(
                "SELECT 1 FROM withdrawals WHERE principal=? AND scope=? AND target=?",
                (principal, scope, target),
            ).fetchone()
            is not None
        )

    def change_world(self, principal, world, *, allowed):
        actor = self.admin()
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT role FROM principals WHERE id=?", (principal,)).fetchone()
            require(row is not None and row[0] in WORLD_ROLES, "invalid_world_grant")
            require(bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", world)), "invalid_world_grant")
            if allowed:
                db.execute("INSERT OR IGNORE INTO worlds VALUES (?,?)", (principal, world))
            else:
                db.execute("DELETE FROM worlds WHERE principal=? AND world=?", (principal, world))
                db.execute(
                    "INSERT OR IGNORE INTO withdrawals VALUES (?,?,?)", (principal, "world", world)
                )
            self.event(
                "world_access_assigned" if allowed else "world_access_removed",
                "allowed",
                "explicit_admin_change",
                principal=principal,
                world=world,
                actor=actor,
                db=db,
            )

    def change_credential(self, fingerprint, status, *, checked=None):
        actor = self.admin()
        require(status in {"suspended", "active", "retired"}, "invalid_credential_status")
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT c.principal,c.issuer,s.status FROM credentials c
                   LEFT JOIN credential_status s USING(fingerprint) WHERE c.fingerprint=?""",
                (fingerprint,),
            ).fetchone()
            require(row is not None, "unknown_credential")
            principal, issuer, old = row
            require(old != "retired", "credential_retired")
            if status == "active":
                require(
                    checked is not None
                    and checked.fingerprint == fingerprint
                    and checked.issuer_fingerprint == issuer
                    and checked.principal == principal,
                    "current_certificate_and_crl_required",
                )
                require(
                    checked.not_before is not None
                    and checked.not_after is not None
                    and checked.not_before <= datetime.now(timezone.utc) < checked.not_after,
                    "credential_expired",
                )
            db.execute(
                "INSERT OR REPLACE INTO credential_status VALUES (?,?)", (fingerprint, status)
            )
            self.event(
                "credential_status_changed",
                "allowed",
                status,
                principal=principal,
                credential=fingerprint,
                actor=actor,
                db=db,
            )

    def revoke_grant(self, grant):
        actor = self.admin()
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT event FROM accounting WHERE json_extract(event,'$.grant')=?
                   AND json_extract(event,'$.event') IN
                   ('simulation_grant_created','simulation_grant_ended')
                   ORDER BY id DESC LIMIT 1""",
                (grant,),
            ).fetchone()
            previous = json.loads(row[0]) if row else {}
            require(previous.get("event") == "simulation_grant_created", "unknown_active_grant")
            db.execute("INSERT OR IGNORE INTO invalid_grants VALUES (?)", (grant,))
            self.event(
                "simulation_grant_withdrawn",
                "allowed",
                "explicit_revocation",
                actor=actor,
                grant=grant,
                principal=previous["principal"],
                credential=previous["credential"],
                character=previous["character"],
                session=previous["session"],
                world=previous["world"],
                instance=previous["world_instance"],
                object_id=previous["object"],
                epoch=previous["epoch"],
                db=db,
            )

    def grant_valid(self, grant):
        if grant is not None:
            with self.database_scope() as db:
                if self.cached_grant is None:
                    invalid = self.read_grant(db, grant)
                else:
                    self.refresh_security_generation(db)
                    invalid = self.cached_grant(db, grant)
                require(not invalid, "simulation_grant_revoked")

    @staticmethod
    def read_grant(db, grant):
        with closing(db.execute("SELECT 1 FROM invalid_grants WHERE id=?", (grant,))) as cursor:
            return cursor.fetchone() is not None

    def set_enabled(self, principal, enabled):
        actor = self.admin()
        with self.database_scope() as db, db:
            changed = db.execute("UPDATE principals SET enabled=? WHERE id=?", (enabled, principal))
            require(changed.rowcount, "unknown_principal")
            self.event(
                "principal_status_changed",
                "allowed",
                "enabled" if enabled else "suspended",
                actor=actor,
                principal=principal,
                db=db,
            )

    def bind(self, principal, fingerprint, issuer, *, environment):
        actor = self.admin()
        require(environment == self.environment, "credential_environment_mismatch")
        require(
            all(re.fullmatch(r"[0-9a-f]{64}", value) for value in (fingerprint, issuer)),
            "invalid_fingerprint",
        )
        with self.database_scope() as db, db:
            db.execute("BEGIN IMMEDIATE")
            require(
                db.execute("SELECT 1 FROM principals WHERE id=?", (principal,)).fetchone(),
                "unknown_principal",
            )
            existing = db.execute(
                "SELECT principal, issuer FROM credentials WHERE fingerprint=?", (fingerprint,)
            ).fetchone()
            if existing:
                require(existing == (principal, issuer), "credential_conflict")
                return
            db.execute("INSERT INTO credentials VALUES (?,?,?)", (fingerprint, issuer, principal))
            self.event(
                "credential_bound",
                "allowed",
                "explicit_binding",
                actor=actor,
                principal=principal,
                credential=fingerprint,
                db=db,
            )

    def authorize_world(self, credential, world):
        role, _ = self.world_binding(credential, world)
        return role

    def world_binding(self, credential, world):
        with self.database_scope() as db:
            args = db, world, credential.fingerprint, credential.principal
            if self.cached_binding is None:
                row = self.read_binding(*args)
            else:
                self.refresh_security_generation(db)
                row = self.cached_binding(*args)
        require(row is not None, "unknown_principal")
        enabled, role, principal, issuer, granted, character, status = row
        require(enabled, "principal_suspended")
        require(
            principal == credential.principal and issuer == credential.issuer_fingerprint,
            "credential_not_bound",
        )
        if status in {"retired", "suspended"}:
            raise Denied("credential_" + status)
        require(role in WORLD_ROLES and granted, "world_access_denied")
        return role, character

    @staticmethod
    def read_binding(db, world, fingerprint, principal):
        with closing(
            db.execute(
                """SELECT p.enabled, p.role, c.principal, c.issuer,
                          EXISTS(SELECT 1 FROM worlds WHERE principal=p.id AND world=?),
                          a.character, s.status
                   FROM principals p LEFT JOIN credentials c ON c.fingerprint=?
                   LEFT JOIN controllers a ON a.principal=p.id
                   LEFT JOIN credential_status s ON s.fingerprint=c.fingerprint
                   WHERE p.id=?""",
                (world, fingerprint, principal),
            )
        ) as cursor:
            return cursor.fetchone()

    def authorize_character(self, credential, world, target=None):
        role, character = self.world_binding(credential, world)
        require(role in CONTROL_ROLES, "character_role_denied")
        require(character is not None, "character_unassigned")
        require(
            (target is None or target == character)
            and any(c.id == character for c in self.characters.values()),
            "character_access_denied",
        )
        return character
