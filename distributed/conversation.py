"""Server-owned private conversation sessions over the existing indoor authority."""

import math
import sqlite3
import time
from collections import deque
from dataclasses import dataclass, field
from uuid import uuid4

from .access import Denied
from .limits import Bucket
from .protocol import CONVERSATION_HISTORY, encode, message
from .revocation import LifecycleError

DEFAULT_REACH = 2.0
INVITATION_SECONDS = 2.0
IDLE_SECONDS = 120.0
TURN_SECONDS = 65.0
PAIR = ("CHAR-000", "NPC-007")


@dataclass(frozen=True)
class Participant:
    connection: str
    character: str
    entity: str
    grant: str
    epoch: int
    name: str


@dataclass
class Session:
    identity: str
    participants: tuple[Participant, ...]
    request: int
    interrupted_target: str
    deadline: float
    revision: int = 1
    status: str = "pending"
    sequence: int = 0
    pending: int | None = None
    turn_deadline: float = 0.0
    transcript: deque = field(default_factory=lambda: deque(maxlen=CONVERSATION_HISTORY))


class Conversations:
    def __init__(self, world, reach=DEFAULT_REACH, context_turns=12):
        if not 0.5 <= reach <= 3 or not 1 <= context_turns <= 16:
            raise ValueError("Talk reach or context retention is outside the supported range")
        self.world = world
        self.trace = deque(maxlen=64)
        self.reach = reach
        self.context_turns = context_turns
        self.sessions = {}
        self.by_peer = {}
        self.characters = {item.id: item for item in world.access.characters.values()}
        self.open_rates = {identity: Bucket(0.2, 2) for identity in self.characters}
        self.message_rates = {identity: Bucket(0.3, 3) for identity in self.characters}

    def send(self, connection, frame):
        peer = self.world.peers.get(connection)
        if peer is not None:
            self.world.enqueue(peer, encode(frame))

    def fanout(self, session, frame):
        for part in session.participants:
            self.send(part.connection, frame)

    def state(self, session, code="accepted"):
        self.fanout(
            session,
            message(
                "conversation_state",
                conversation=session.identity,
                request=session.request,
                revision=session.revision,
                status=session.status,
                code=code,
                participants=[
                    dict(id=part.entity, name=part.name) for part in session.participants
                ],
            ),
        )

    def reject(self, peer, value, code):
        identity = self.by_peer.get(peer.identity)
        session = self.sessions.get(identity)
        # A stale or guessed identifier never addresses another participant's session.
        if session and value.get("conversation") != identity:
            return
        self.send(
            peer.identity,
            message(
                "conversation_state",
                conversation=session.identity if session else "none",
                request=value["request"],
                revision=session.revision if session else 0,
                status=session.status if session else "closed",
                code=code,
                participants=[dict(id=p.entity, name=p.name) for p in session.participants]
                if session
                else [],
            ),
        )

    def actor(self, peer):
        if (
            peer is None
            or peer.termination is not None
            or peer.writer.is_closing()
            or self.world.character_leases.get(peer.character) != peer.identity
        ):
            return None
        actor = self.world.interior.sessions.get(peer.identity)
        return actor if actor is not None and actor.grant == peer.grant else None

    def current(self, session, *, check_live=False):
        actors = []
        for part in session.participants:
            peer = self.world.peers.get(part.connection)
            actor = self.actor(peer)
            if (
                actor is None
                or peer.character != part.character
                or actor.identity != part.entity
                or actor.epoch != part.epoch
                or actor.grant != part.grant
            ):
                return None
            if check_live:
                try:
                    self.world.check_live(peer)
                except (Denied, LifecycleError, sqlite3.Error):
                    return None
            actors.append(actor)
        return actors if self.reachable(*actors) else None

    def reachable(self, first, second):
        return math.dist(
            first.point, second.point
        ) <= self.reach and self.world.interior.navigation.clear(first.point, second.point)

    def open(self, peer, value, now):
        first = self.actor(peer)
        target = self.world.interior.actors.get(value["target"])
        other = self.world.peers.get(target.session) if target else None
        second = self.actor(other)
        if first is None or second is None:
            return "participant_unavailable"
        codes = tuple(self.characters[p.character].code for p in (peer, other))
        if codes != PAIR:
            return "participant_denied"
        if second.epoch != value["target_epoch"]:
            return "obsolete_epoch"
        if any(p.identity in self.by_peer for p in (peer, other)) or len(self.sessions) >= 8:
            return "conversation_busy"
        distance = math.dist(first.point, second.point)
        clear = self.world.interior.navigation.clear(first.point, second.point)
        result = (
            "out_of_reach"
            if distance > self.reach
            else "interaction_blocked"
            if not clear
            else "accepted"
        )
        self.trace.append(
            {
                "event": "admission",
                "result": result,
                "distance_m": distance,
                "clear": clear,
                "frame": self.world.interior.frame_id,
                "target": second.identity,
                "epoch": second.epoch,
                "kara": first.point,
                "bob": second.point,
            }
        )
        if result != "accepted":
            return result
        try:
            self.world.check_live(other)
        except (Denied, LifecycleError, sqlite3.Error):
            return "participant_unavailable"
        participants = tuple(
            Participant(
                p.identity,
                p.character,
                a.identity,
                a.grant,
                a.epoch,
                self.characters[p.character].name,
            )
            for p, a in ((peer, first), (other, second))
        )
        target = second.target if second.activity in {"moving", "planning"} else "none"
        session = Session(
            uuid4().hex, participants, value["request"], target, now + INVITATION_SECONDS
        )
        self.sessions[session.identity] = session
        for part, actor in zip(participants, (first, second), strict=True):
            self.by_peer[part.connection] = session.identity
            actor.conversation_hold = True
            # The last committed pose already passed the room collision step.
            actor.fence_controls()
            self.world.interior.touch(actor)
        second.route = ()
        second.activity = "conversing"
        self.trace.append({"event": "reserved", "target": second.identity, "epoch": second.epoch})
        self.state(session)
        self.world.publish_interior()
        return None

    def close(self, session, code):
        self.sessions.pop(session.identity, None)
        for index, part in enumerate(session.participants):
            self.by_peer.pop(part.connection, None)
            actor = self.world.interior.sessions.get(part.connection)
            if actor is None or actor.epoch != part.epoch:
                continue
            actor.conversation_hold = False
            actor.fence_controls()
            if index == 1:
                actor.activity = "reassessing"
                actor.outcome = "none"
                target = session.interrupted_target
                peer = self.world.peers.get(part.connection)
                if self.actor(peer) is actor and self.world.interior.navigation.route(
                    actor.point, target
                ):
                    self.world.interior.intent(actor, target)
            self.world.interior.touch(actor)
        self.trace.append({"event": "closed", "reason": code})
        session.status = "closed"
        session.revision += 1
        session.pending = None
        self.state(session, code)
        self.world.publish_interior()

    def disconnect(self, connection, code="participant_unavailable"):
        if session := self.sessions.get(self.by_peer.get(connection)):
            self.close(session, code)

    def tick(self, now):
        for session in tuple(self.sessions.values()):
            actors = self.current(session, check_live=session.status == "pending")
            if actors is None:
                self.close(session, "scope_changed")
            elif now >= session.deadline:
                self.close(session, "expired")
            elif session.status == "pending":
                first, second = actors
                second.yaw = math.atan2(
                    first.point[0] - second.point[0], first.point[1] - second.point[1]
                )
                self.world.interior.touch(second)
                self.trace.append(
                    {"event": "active", "target": second.identity, "epoch": second.epoch}
                )
                session.status = "active"
                session.revision += 1
                session.deadline = now + IDLE_SECONDS
                self.state(session)
                self.world.publish_interior()
            elif session.pending is not None and now >= session.turn_deadline:
                self.finish_turn(session, None, now)

    def add(self, session, index, text):
        session.sequence += 1
        session.revision += 1
        speaker = session.participants[index].entity
        session.transcript.append(dict(role="visitor" if index == 0 else "responder", text=text))
        self.fanout(
            session,
            message(
                "conversation_event",
                conversation=session.identity,
                revision=session.revision,
                sequence=session.sequence,
                speaker=speaker,
                text=text,
            ),
        )

    def finish_turn(self, session, text, now):
        session.pending = None
        session.status = "active"
        session.deadline = now + IDLE_SECONDS
        if text is not None:
            self.add(session, 1, text)
        else:
            session.revision += 1
        self.state(session, "accepted" if text is not None else "provider_unavailable")

    def handle(self, peer, value):
        now = time.monotonic()
        actor = self.actor(peer)
        interior = self.world.interior
        if (
            actor is None
            or value["world_instance"] != self.world.instance
            or value["building"] != interior.building
            or value["zone"] != interior.zone
            or value["epoch"] != actor.epoch
            or value["grant"] != actor.grant
        ):
            self.reject(peer, value, "obsolete_binding")
            return
        if value["request"] <= peer.conversation_request:
            return
        peer.conversation_request = value["request"]
        kind = value["type"]
        if kind == "conversation_open":
            code = (
                self.open(peer, value, now)
                if self.open_rates[peer.character].take()
                else "rate_limit"
            )
            if code:
                self.reject(peer, value, code)
            return
        session = self.sessions.get(self.by_peer.get(peer.identity))
        if session is None or value["conversation"] != session.identity:
            return
        if self.current(session, check_live=True) is None or now >= session.deadline:
            self.close(session, "scope_changed")
            return
        if kind == "conversation_close":
            self.close(session, "ended")
            return
        if value["revision"] != session.revision:
            return
        first, second = session.participants
        if kind == "conversation_send" and peer.identity == first.connection:
            if session.status != "active":
                self.reject(peer, value, "turn_pending")
                return
            if not self.message_rates[peer.character].take():
                self.reject(peer, value, "rate_limit")
                return
            self.add(session, 0, value["text"])
            session.pending = session.sequence
            session.turn_deadline = now + TURN_SECONDS
            session.deadline = now + IDLE_SECONDS
            session.status = "thinking"
            self.state(session)
            self.send(
                second.connection,
                message(
                    "conversation_turn_request",
                    conversation=session.identity,
                    epoch=second.epoch,
                    revision=session.revision,
                    sequence=session.sequence,
                    participant=first.character,
                    history=list(session.transcript)[-self.context_turns :],
                ),
            )
        elif (
            kind == "conversation_turn_submit"
            and peer.identity == second.connection
            and session.pending == value["sequence"]
        ):
            text = (
                value["text"]
                if value["code"] == "accepted" and now < session.turn_deadline
                else None
            )
            self.finish_turn(session, text, now)
        else:
            self.reject(peer, value, "participant_denied")
