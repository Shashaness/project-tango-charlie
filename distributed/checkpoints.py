"""Recoverable world data and bounded historical metrics in an attached SQLite file."""

import json
import logging
import math
import os
import sqlite3
import time
from contextlib import closing, contextmanager

from game.spatial import EntityPose, legacy_regional_pose, yaw

from .access import check_path
from .catalog import fingerprint, pedestrian_recovery_contract
from .database import database_file_identity
from .object_recovery import (
    POLICIES,
    SCHEMA_VERSION,
    restore,
    settled_record,
)
from .object_recovery import (
    scope as object_scope,
)
from .protocol import state, unique_pairs, vector
from .world import RecoveryLocation, initial_motion

INDOOR_POLICY = "autonomous_indoor_pose"
INDOOR_VERSION = 1
HISTORY_ROWS = 1440
MAX_BYTES = 4 * 1024 * 1024
LOG = logging.getLogger(__name__)
OBJECT_SCHEMA = """CREATE TABLE recovery.objects (
    world_object TEXT PRIMARY KEY, policy TEXT NOT NULL, schema_version INTEGER NOT NULL,
    compatibility TEXT NOT NULL, placement TEXT NOT NULL, generation INTEGER NOT NULL
)"""
SCHEMA = (
    "CREATE TABLE recovery.metadata (scope TEXT NOT NULL, generation INTEGER NOT NULL)",
    "CREATE TABLE recovery.locations (character TEXT PRIMARY KEY, transform TEXT NOT NULL)",
    """CREATE TABLE recovery.metrics (
           id INTEGER PRIMARY KEY, sampled_at REAL NOT NULL, sample TEXT NOT NULL
       )""",
    "PRAGMA recovery.user_version = 1",
)


class Checkpoints:
    def __init__(self, access, path, *, initialize=False, location_seconds=60, metrics_seconds=60):
        for interval in (location_seconds, metrics_seconds):
            if not math.isfinite(interval) or interval < 1:
                raise ValueError("Checkpoint intervals must be finite and at least one second")
        self.access = access
        self.path = check_path(path)
        if initialize:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        self.identity = database_file_identity(self.path)
        if self.identity == access.database.identity:
            raise ValueError("Recovery and identity stores must be distinct files")
        self.location_seconds = location_seconds
        self.metrics_seconds = metrics_seconds
        self.next_location = self.next_metrics = 0
        self.generation = self.transactions = self.written = self.failures = 0
        self.duration_ms = self.delay_ms = self.max_pending = 0
        self.initialize = initialize
        self.dirty_objects = set()
        self.saved_objects = {}
        self.saved_indoor = {}
        self.objects_written = 0

    def load(self, world):
        scope = json.dumps(
            [
                world.access.environment,
                world.world,
                pedestrian_recovery_contract(world.compatibility, world.registry.objects),
            ],
            sort_keys=True,
        )
        with self.access.database_scope() as db:
            self.identity_busy_timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
            db.execute("ATTACH DATABASE ? AS recovery", (self.path.as_uri() + "?mode=rw",)).close()
            self.verify_file()
            db.execute("PRAGMA recovery.synchronous = FULL").close()
            page_size = db.execute("PRAGMA recovery.page_size").fetchone()[0]
            maximum = MAX_BYTES // page_size
            if db.execute(f"PRAGMA recovery.max_page_count = {maximum}").fetchone()[0] > maximum:
                raise sqlite3.OperationalError("Recovery store exceeds configured quota")
            with db:
                db.execute("BEGIN").close()
                if self.initialize:
                    for statement in SCHEMA:
                        db.execute(statement).close()
                    db.execute("INSERT INTO recovery.metadata VALUES (?, 0)", (scope,)).close()
                version = db.execute("PRAGMA recovery.user_version").fetchone()[0]
                if version not in (1, 2):
                    raise ValueError("Unsupported recovery store")
                rows = db.execute(
                    "SELECT scope, generation FROM recovery.metadata LIMIT 2"
                ).fetchall()
                if (
                    len(rows) != 1
                    or rows[0][0] != scope
                    or type(rows[0][1]) is not int
                    or rows[0][1] < 0
                ):
                    raise ValueError("Invalid recovery scope or generation")
                self.generation = rows[0][1]
                if version == 1:
                    db.execute(OBJECT_SCHEMA).close()
                    db.execute("PRAGMA recovery.user_version = 2").close()
                self.load_objects(db, world)
                characters = {character.id for character in self.access.characters.values()}
                rows = db.execute(
                    "SELECT character, transform FROM recovery.locations LIMIT ?",
                    (len(characters) + 1,),
                ).fetchall()
                for character, transform in rows:
                    if character not in characters:
                        raise ValueError("Unknown character in recovery store")
                    position, orientation = json.loads(transform)
                    state(initial_motion(position, orientation))
                    pose = legacy_regional_pose(character, initial_motion(position, orientation))
                    location = RecoveryLocation(pose.position_m, pose.orientation_xyzw)
                    if world.registry.safe_location(location):
                        world.registry.recovery[character] = location
        now = time.monotonic()
        self.next_location = now + self.location_seconds
        self.next_metrics = now + self.metrics_seconds
        self.previous_metrics = None

    def load_objects(self, db, world):
        rows = db.execute(
            "SELECT world_object, policy, schema_version, compatibility, placement, generation "
            "FROM recovery.objects LIMIT 129"
        ).fetchall()
        if len(rows) > 128:
            raise ValueError("Recovery object count exceeds configured limit")
        for identity, policy, version, compatibility, placement, generation in rows:
            if identity in world.interior.actors:
                self.load_indoor(
                    world, identity, policy, version, compatibility, placement, generation
                )
                continue
            vehicle = world.registry.objects.get(identity)
            try:
                if (
                    vehicle is None
                    or identity not in POLICIES
                    or POLICIES[identity] != policy
                    or version != SCHEMA_VERSION
                    or compatibility != object_scope(world, vehicle)
                    or type(generation) is not int
                    or not 0 < generation <= self.generation
                    or not isinstance(placement, str)
                    or len(placement) > 4096
                ):
                    raise ValueError("Incompatible parked recovery record")
                recovered = restore(
                    world.registry, vehicle, json.loads(placement, object_pairs_hook=unique_pairs)
                )
            except (ValueError, TypeError, RecursionError) as error:
                fallback = "Using authored placement"
                if (
                    vehicle is not None
                    and identity in POLICIES
                    and settled_record(world.registry, vehicle) is None
                ):
                    vehicle.quarantined = True
                    fallback = "Authored placement quarantined"
                LOG.warning("Rejected parked recovery for %r: %s. %s.", identity, error, fallback)
            else:
                self.saved_objects[identity] = settled_record(world.registry, recovered)

    @staticmethod
    def indoor_scope(world, actor):
        return fingerprint(
            [
                world.world,
                world.interior.projection,
                world.interior.configs[actor.asset],
            ]
        )

    def load_indoor(self, world, identity, policy, version, compatibility, placement, generation):
        actor = world.interior.actors[identity]
        try:
            if (
                policy != INDOOR_POLICY
                or version != INDOOR_VERSION
                or compatibility != self.indoor_scope(world, actor)
                or type(generation) is not int
                or not 0 < generation <= self.generation
                or not isinstance(placement, str)
                or len(placement) > 256
            ):
                raise ValueError("Incompatible indoor recovery record")
            record = json.loads(placement, object_pairs_hook=unique_pairs)
            vector(record, 3)
            x, z, yaw_radians = record
            if abs(yaw_radians) > math.pi or not world.interior.navigation.clear((x, z), (x, z)):
                raise ValueError("Indoor recovery pose lacks clearance")
            pose = world.frames.validate_pose(
                EntityPose(
                    identity,
                    world.interior.frame_id,
                    (x, world.interior.navigation.height, z),
                    yaw(yaw_radians),
                    model_id="pedestrian",
                )
            )
        except (ValueError, TypeError, RecursionError) as error:
            LOG.warning("Rejected indoor recovery for %r: %s", identity, error)
        else:
            actor.point, actor.yaw = pose.position_m[::2], yaw_radians
            self.saved_indoor[identity] = record

    def mark_parked(self, world, vehicle):
        record = settled_record(world.registry, vehicle)
        if record is not None and record != self.saved_objects.get(vehicle.identity):
            self.dirty_objects.add(vehicle.identity)
            return True
        if record is not None:
            self.dirty_objects.discard(vehicle.identity)
        return False

    def verify_file(self):
        if database_file_identity(self.path) != self.identity:
            raise sqlite3.OperationalError("Recovery database file was replaced")

    @contextmanager
    def batch(self):
        self.verify_file()
        with self.access.database_scope() as db:
            db.execute("PRAGMA busy_timeout = 0").close()
            try:
                with db:
                    yield db
            finally:
                db.execute(f"PRAGMA busy_timeout = {self.identity_busy_timeout}").close()

    def flush(self, world, *, final=False, transition=False):
        now = time.monotonic()
        location_due = now >= self.next_location
        metrics_due = now >= self.next_metrics
        dirty = world.registry.dirty_recovery
        self.max_pending = max(self.max_pending, len(dirty) + len(self.dirty_objects))
        records = []
        objects = {}
        indoor = {}
        if location_due or final or transition:
            for character in sorted(dirty):
                location = world.registry.recovery[character]
                records.append((character, json.dumps([location.position, location.orientation])))
            for identity in sorted(self.dirty_objects):
                vehicle = world.registry.objects[identity]
                record = settled_record(world.registry, vehicle)
                if record is not None and record != self.saved_objects.get(identity):
                    objects[identity] = record
            for identity, actor in world.interior.actors.items():
                record = [*actor.point, actor.yaw]
                if actor.epoch and record != self.saved_indoor.get(identity):
                    indoor[identity] = record
        metrics = None
        if metrics_due or final:
            stats = world.stats()
            counters = (
                "seconds",
                "cpu_seconds",
                "messages_in",
                "messages_out",
                "updates",
                "rejected",
            )
            current = {key: stats[key] for key in counters}
            previous = self.previous_metrics or dict.fromkeys(counters, 0)
            metrics = {key: round(current[key] - previous[key], 6) for key in counters}
            metrics.update(
                sessions=stats["sessions"],
                queued_bytes=stats["queued_bytes"],
                peak_rss_bytes=stats["peak_rss_bytes"],
                peak_queued_bytes=stats["peak_queued_bytes"],
            )
        deadlines = [
            deadline
            for due, deadline in (
                (location_due, self.next_location),
                (metrics_due, self.next_metrics),
            )
            if due
        ]
        if deadlines:
            self.delay_ms = max(self.delay_ms, (now - min(deadlines)) * 1000)
        if location_due:
            self.next_location = now + self.location_seconds
        if metrics_due:
            self.next_metrics = now + self.metrics_seconds
        if not records and not objects and not indoor and metrics is None:
            return
        with self.batch() as db:
            if records:
                db.executemany(
                    """INSERT INTO recovery.locations VALUES (?, ?)
                       ON CONFLICT(character) DO UPDATE SET transform = excluded.transform""",
                    records,
                ).close()
            if objects:
                db.executemany(
                    """INSERT INTO recovery.objects VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(world_object) DO UPDATE SET policy = excluded.policy,
                       schema_version = excluded.schema_version,
                       compatibility = excluded.compatibility,
                       placement = excluded.placement, generation = excluded.generation""",
                    [
                        (
                            identity,
                            POLICIES[identity],
                            SCHEMA_VERSION,
                            object_scope(world, world.registry.objects[identity]),
                            json.dumps(record),
                            self.generation + 1,
                        )
                        for identity, record in objects.items()
                    ],
                ).close()
            if indoor:
                db.executemany(
                    """INSERT INTO recovery.objects VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(world_object) DO UPDATE SET policy = excluded.policy,
                       schema_version = excluded.schema_version,
                       compatibility = excluded.compatibility,
                       placement = excluded.placement, generation = excluded.generation""",
                    [
                        (
                            identity,
                            INDOOR_POLICY,
                            INDOOR_VERSION,
                            self.indoor_scope(world, world.interior.actors[identity]),
                            json.dumps(record),
                            self.generation + 1,
                        )
                        for identity, record in indoor.items()
                    ],
                ).close()
            if records or objects or indoor:
                with closing(
                    db.execute(
                        "UPDATE recovery.metadata SET generation = generation + 1 "
                        "WHERE generation = ?",
                        (self.generation,),
                    )
                ) as cursor:
                    if cursor.rowcount != 1:
                        raise sqlite3.OperationalError("Recovery generation changed")
            if metrics is not None:
                cursor = db.execute(
                    "INSERT INTO recovery.metrics (sampled_at, sample) VALUES (?, ?)",
                    (time.time(), json.dumps(metrics)),
                )
                newest = cursor.lastrowid
                cursor.close()
                db.execute(
                    "DELETE FROM recovery.metrics WHERE id <= ?", (newest - HISTORY_ROWS,)
                ).close()
        if records or objects or indoor:
            self.saved_indoor.update(indoor)
            self.generation += 1
            self.written += len(records) + len(objects)
            self.objects_written += len(objects)
            dirty.difference_update(character for character, _ in records)
            self.dirty_objects.difference_update(objects)
            self.saved_objects.update(objects)
            for identity in objects:
                LOG.info(
                    "Parked checkpoint committed for %s at generation %d", identity, self.generation
                )
        if metrics is not None:
            self.previous_metrics = current
        self.transactions += 1
        self.duration_ms = max(self.duration_ms, (time.monotonic() - now) * 1000)

    def stats(self):
        return {
            "generation": self.generation,
            "transactions": self.transactions,
            "records_written": self.written,
            "objects_written": self.objects_written,
            "failures": self.failures,
            "max_pending": self.max_pending,
            "max_duration_ms": round(self.duration_ms, 3),
            "max_scheduling_delay_ms": round(self.delay_ms, 3),
        }
