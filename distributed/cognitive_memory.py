"""Local, character-owned experience store. All retrieved content is advisory."""

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .characters import load_characters, uuid_v4

VERSION = 1
ROW_LIMIT = 512
OBSERVATION_LIMIT = 128
RETENTION = 90 * 86400
CONTEXT_LIMIT = 4
TEXT_BYTES = 320
SECRET_LIKE = re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")
CATEGORIES = {"episode", "social", "summary", "fact", "belief", "commitment", "intention"}
PROPOSED = CATEGORIES - {"episode"}
WORDS = re.compile(r"[^\W_]{3,}", re.UNICODE)
COMMON = set(
    "about again earlier from have hello remember said that the their this was what when "
    "with would you your our talked talk discuss discussed previous please".split()
)


@dataclass(frozen=True)
class MemoryProposal:
    category: str
    text: str


@dataclass(frozen=True)
class CognitiveReply:
    text: str
    proposal: MemoryProposal | None = None


def bounded_text(value):
    if not isinstance(value, str) or not value.isprintable() or SECRET_LIKE.search(value):
        return ""
    return value.encode("utf-8")[:TEXT_BYTES].decode("utf-8", errors="ignore").strip()


class CharacterMemory:
    def __init__(self, character, directory, *, clock=time.time):
        identity = load_characters()[character]
        if identity.kind != "ai":
            raise ValueError("Memory requires an autonomous character")
        self.character = identity.code
        self.owner = identity.id
        self.clock = clock
        directory = Path(directory).expanduser().resolve()
        if directory.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Memory directory must be outside the source repository")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if directory.stat().st_mode & 0o077:
            raise ValueError("Memory directory must be private")
        self.path = directory / f"{self.owner}.sqlite3"
        if self.path.is_symlink():
            raise ValueError("Memory file must be local to the private directory")
        self.db = sqlite3.connect(self.path, timeout=0.05, isolation_level="IMMEDIATE")
        try:
            self.path.chmod(0o600)
            self.db.execute("PRAGMA secure_delete = ON")
            self.initialize()
        except BaseException:
            self.close()
            raise

    def initialize(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self.db.execute("CREATE TABLE owner (id TEXT NOT NULL)")
                self.db.execute("INSERT INTO owner VALUES (?)", (self.owner,))
                self.db.execute("""
                    CREATE TABLE memory (
                        event TEXT NOT NULL, category TEXT NOT NULL, provenance TEXT NOT NULL,
                        participant TEXT, text TEXT NOT NULL, created INTEGER NOT NULL,
                        PRIMARY KEY (event, provenance)
                    )
                """)
                self.db.execute(f"PRAGMA user_version = {VERSION}")
            if version not in (0, VERSION):
                raise ValueError("Unsupported cognitive memory schema")
            if self.db.execute("SELECT id FROM owner").fetchall() != [(self.owner,)]:
                raise ValueError("Cognitive memory owner mismatch")
            self.prune()

    def close(self):
        self.db.close()

    def prune(self):
        self.db.execute("DELETE FROM memory WHERE created <= ?", (int(self.clock()) - RETENTION,))
        for observation, maximum in (
            (True, OBSERVATION_LIMIT),
            (False, ROW_LIMIT - OBSERVATION_LIMIT),
        ):
            self.db.execute(
                """
                DELETE FROM memory WHERE rowid IN (
                    SELECT rowid FROM memory WHERE (participant IS NULL) = ?
                    ORDER BY created DESC, rowid DESC LIMIT -1 OFFSET ?
                )
            """,
                (observation, maximum),
            )

    def _write(self, event, participant, record, extra=None):
        category, source, text = record
        timestamp = int(self.clock())
        with self.db:
            added = self.db.execute(
                "INSERT INTO memory VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(event, provenance) DO NOTHING",
                (event, category, source, participant, text, timestamp),
            )
            if added.rowcount and extra is not None:
                category, source, text = extra
                self.db.execute(
                    "INSERT INTO memory VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(event, provenance) DO NOTHING",
                    (event, category, source, participant, text, timestamp),
                )
            self.prune()

    def completed_turn(self, conversation, sequence, participant, text, proposal=None):
        try:
            canonical = UUID(hex=conversation).hex
        except (ValueError, TypeError, AttributeError):
            return
        if canonical != conversation or type(sequence) is not int or sequence < 1:
            return
        if not uuid_v4(participant) or participant == self.owner:
            return
        claim = bounded_text(text)
        if not claim:
            return
        extra = None
        if (
            isinstance(proposal, MemoryProposal)
            and isinstance(proposal.category, str)
            and proposal.category in PROPOSED
            and isinstance(proposal.text, str)
            and len(proposal.text.encode("utf-8", errors="replace")) <= TEXT_BYTES
            and (inference := bounded_text(proposal.text))
        ):
            extra = (proposal.category, "provider_inference", inference)
        self._write(
            f"turn:{conversation}:{sequence}",
            participant,
            ("summary", "participant_claim", claim),
            extra,
        )

    def observe(self, instance, epoch, revision, observation):
        if observation.character != self.character or observation.outcome not in {
            "arrived",
            "blocked",
            "unreachable",
        }:
            return
        text = bounded_text(
            f"{observation.building}/{observation.zone}: "
            f"workstation {observation.target}, navigation outcome {observation.outcome}"
        )
        self._write(
            f"world:{instance}:{epoch}:{revision}",
            None,
            ("episode", "historical_world_observation", text),
        )

    def retrieve(self, participant, query):
        if not uuid_v4(participant) or participant == self.owner:
            return ()
        terms = set(WORDS.findall(query.casefold())) - COMMON
        recall = bool(re.search(r"\b(remember|earlier|previous|last time|again)\b", query, re.I))
        matches = []
        rows = self.db.execute(
            "SELECT category, provenance, text, created, rowid FROM memory "
            "WHERE created > ? AND (participant = ? OR participant IS NULL)",
            (int(self.clock()) - RETENTION, participant),
        )
        for category, provenance, text, created, rowid in rows:
            overlap = len(terms.intersection(WORDS.findall(text.casefold())))
            if not overlap and not (recall and provenance != "historical_world_observation"):
                continue
            priority = category in {"commitment", "intention"}
            matches.append(
                (
                    (overlap, priority, created, rowid),
                    {
                        "category": category,
                        "provenance": provenance,
                        "text": text,
                    },
                )
            )
        return tuple(row for _, row in sorted(matches, reverse=True)[:CONTEXT_LIMIT])
