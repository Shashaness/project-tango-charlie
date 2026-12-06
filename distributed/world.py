"""Authoritative in-memory object records and transactional simulation grants."""

import math
import time
from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

from .catalog import MAX_SESSIONS as MAX_SESSIONS
from .catalog import PILOT_ASSET as PILOT_ASSET
from .catalog import (
    Activity,
    Lifetime,
    Mobility,
    Replication,
    load_catalog,
    load_collision,
    load_spawns,
    yaw_quaternion,
)
from .collision import CollisionWorld, InvalidCollision
from .protocol import ProtocolError, identifier
from .protocol import state as validate_motion
from .validation import MotionBudget, prepare_states, validate_pilot


@dataclass
class WorldObject:
    definition: dict
    state: dict
    revision: int = 0
    epoch: int = 0
    authority: str | None = None
    group: str | None = None
    activity: Activity = Activity.INACTIVE
    time_ms: int = 0
    motion_budget: MotionBudget | None = None
    unsupported_ticks: int = 0
    supported: bool = True

    @property
    def identity(self):
        return self.definition["id"]

    def wire(self):
        return self.definition | {
            "authority": self.authority,
            "group": self.group,
            "state": self.state,
            "revision": self.revision,
            "epoch": self.epoch,
            "activity": self.activity.value,
            "time_ms": self.time_ms,
            "owner": None,
            "container": self.definition["parent"],
        }


@dataclass(frozen=True)
class AuthorityGroup:
    members: tuple
    authority: str | None
    epoch: int


@dataclass(frozen=True)
class RecoveryLocation:
    position: tuple
    orientation: tuple


def initial_motion(position, orientation):
    return {
        "sequence": 0,
        "tick": 0,
        "clip": "Idle",
        "position": position,
        "orientation": orientation,
        "linear_velocity": [0, 0, 0],
        "angular_velocity": [0, 0, 0],
    }


class Registry:
    def __init__(
        self,
        catalog=None,
        clock=time.monotonic,
        *,
        collision=None,
        spawns=None,
        recovery=False,
    ):
        catalog = load_catalog()[1] if catalog is None else catalog
        self.clock = clock
        self.spawns = load_spawns() if spawns is None else spawns
        self.collision = CollisionWorld(load_collision()) if collision is None else collision
        self.revision = 0
        self.objects = {
            identity: WorldObject(
                deepcopy(row),
                initial_motion(row["position"], row["orientation"])
                if row["replication"] == Replication.CONTINUOUS
                else deepcopy(row["initial"]),
            )
            for identity, row in catalog.items()
        }
        self.avatars = {}
        self.groups = {}
        self.recovery = {} if recovery else None
        self.dirty_recovery = set()
        for proxy in self.collision.proxies.values():
            if proxy.moving:
                obj = self.objects.get(proxy.identity)
                if (
                    obj is None
                    or obj.definition["replication"] != Replication.ON_CHANGE
                    or obj.state.keys() != {"progress", "locked"}
                ):
                    raise ValueError("Moving collision proxy has no authoritative state")
        for position in self.spawns:
            self.collision.validate_spawn(position, self.collision_state)

    def collision_state(self, identity):
        return self.objects[identity].state

    def stamp(self, rows, now=None):
        timestamp = int((self.clock() if now is None else now) * 1000)
        self.revision += 1
        for obj in rows:
            obj.revision, obj.time_ms = self.revision, timestamp
        return tuple(rows)

    def snapshot(self):
        return self.revision, [obj.wire() for obj in self.objects.values()]

    def register(self, session, asset, slot, *, character=None):
        if asset != PILOT_ASSET:
            raise ProtocolError("Only the approved pilot can be registered", "unsupported_asset")
        if session in self.avatars:
            raise ProtocolError("Session already has a demo avatar", "already_registered")
        identity = f"avatar:{uuid4().hex}"
        position = self.spawns[slot].copy()
        self.collision.validate_spawn(position, self.collision_state)
        orientation = yaw_quaternion(180 if slot % 2 else 0)
        location = self.recovery.get(character) if self.recovery is not None else None
        if location is not None and self.safe_location(location):
            occupied = any(
                math.dist(location.position, self.objects[key].state["position"]) < 1
                for key in self.avatars.values()
            )
            if not occupied:
                position, orientation = list(location.position), list(location.orientation)
        definition = dict(
            id=identity,
            label="Pilot",
            asset=asset,
            position=position,
            orientation=orientation,
            bounds=None,
            parent=None,
            mobility=Mobility.KINETIC.value,
            replication=Replication.CONTINUOUS.value,
            capabilities=["simulate"],
            lifetime=Lifetime.SESSION.value,
            initial={},
        )
        now = self.clock()
        obj = WorldObject(
            definition,
            initial_motion(position, orientation),
            epoch=1,
            authority=session,
            activity=Activity.ACTIVE,
            motion_budget=MotionBudget(now, now, position[1]),
        )
        self.objects[identity] = obj
        self.avatars[session] = identity
        self.stamp([obj], now)
        return obj

    def safe_location(self, location):
        try:
            self.collision.validate_spawn(location.position, self.collision_state)
        except InvalidCollision:
            return False
        return True

    def remember_location(self, character, obj):
        if self.recovery is None or not obj.supported:
            return
        location = RecoveryLocation(tuple(obj.state["position"]), tuple(obj.state["orientation"]))
        if location != self.recovery.get(character) and self.safe_location(location):
            self.recovery[character] = location
            self.dirty_recovery.add(character)

    def continuous(self, identity):
        obj = self.objects.get(identity)
        if obj is None:
            raise ProtocolError("Unknown object", "unknown_object")
        if obj.definition["replication"] != Replication.CONTINUOUS:
            raise ProtocolError("Object is not continuously replicated", "replication_policy")
        return obj

    def validate_update(self, session, identity, state, epoch):
        obj = self.continuous(identity)
        validate_motion(state)
        if obj.authority != session or session is None:
            raise ProtocolError("Session lacks simulation authority", "unauthorized")
        if obj.epoch != epoch:
            raise ProtocolError("Obsolete authority epoch", "obsolete_epoch")
        if state["sequence"] <= obj.state["sequence"] or state["tick"] < obj.state["tick"]:
            raise ProtocolError("Stale sequence or simulation tick", "stale_update")
        return obj

    def update(self, session, identity, state, epoch, activity):
        obj = self.validate_update(session, identity, state, epoch)
        if obj.group:
            raise ProtocolError(
                "Grouped state requires a complete server transaction", "group_state"
            )
        next_activity = Activity(activity)
        now = self.clock()
        budget = obj.motion_budget
        if budget is None:
            raise ProtocolError(
                "Object has no enabled individual motion policy", "replication_policy"
            )
        next_budget, duration = validate_pilot(obj.state, state, budget, now)
        unsupported_ticks, supported = self.collision.validate(
            obj.state, state, duration, obj.unsupported_ticks, self.collision_state
        )
        if next_activity == Activity.SLEEPING and (
            state["clip"] != "Idle"
            or math.hypot(*state["linear_velocity"]) >= 0.03
            or math.hypot(*state["angular_velocity"]) >= 0.03
        ):
            next_activity = Activity.ACTIVE
        obj.state, obj.activity, obj.motion_budget = deepcopy(state), next_activity, next_budget
        obj.unsupported_ticks, obj.supported = unsupported_ticks, supported
        self.stamp([obj], now)
        return obj

    def on_change(self, identity, state):
        obj = self.objects.get(identity)
        if obj is None or obj.definition["replication"] != Replication.ON_CHANGE:
            raise ProtocolError("Object does not accept on-change state", "replication_policy")
        initial = obj.definition["initial"]
        valid = isinstance(state, dict) and state.keys() == initial.keys()
        if valid and "progress" in initial:
            valid = (
                type(state["progress"]) in (int, float)
                and 0 <= state["progress"] <= 1
                and type(state["locked"]) is bool
            )
        if not valid:
            raise ProtocolError("Invalid on-change state", "invalid_state")
        if obj.state == state:
            return ()
        proxy = self.collision.proxies.get(identity)
        if proxy is not None and proxy.moving:
            if state["locked"] and state["progress"] != 0:
                raise ProtocolError("Locked obstacle must be closed", "collision_transition")
            before, after = proxy.bounds(obj.state), proxy.bounds(state)
            if before != after:
                union = (
                    tuple(map(min, before[0], after[0])),
                    tuple(map(max, before[1], after[1])),
                )
                for avatar in self.avatars.values():
                    position = self.objects[avatar].state["position"]
                    if self.collision.swept(position, position, [union]):
                        raise ProtocolError("Obstacle would hit a pilot", "collision_transition")
        prepared = deepcopy(state)
        now = self.clock()
        obj.state = prepared
        return self.stamp([obj], now)

    def set_group(self, group, members, authority=None):
        """Commit complete membership and grant together, including revocation/dissolution."""
        identifier(group)
        previous = self.groups.get(group)
        members = tuple(members)
        if len(set(members)) != len(members) or (not members and (not previous or authority)):
            raise ProtocolError("Invalid authority group membership", "invalid_group")
        if members and len(members) < 2:
            raise ProtocolError("Groups require at least two objects", "invalid_group")
        if authority is not None and authority not in self.avatars:
            raise ProtocolError("Authority session is not registered", "invalid_group")
        old = set(previous.members) if previous else set()
        affected = [self.continuous(identity) for identity in sorted(old | set(members))]
        for obj in affected:
            if (
                obj.definition["lifetime"] != Lifetime.WORLD
                or obj.group not in (None, group)
                or (obj.authority is not None and obj.group != group)
            ):
                raise ProtocolError("Group conflicts with an existing grant", "invalid_group")
        epoch = max(obj.epoch for obj in affected) + 1
        now = self.clock()
        for obj in affected:
            retained = obj.identity in members
            obj.group = group if retained else None
            obj.authority = authority if retained else None
            obj.epoch = epoch
            obj.activity = Activity.ACTIVE if obj.authority else Activity.INACTIVE
            obj.state = obj.state | {"sequence": 0, "tick": 0}
        if members:
            self.groups[group] = AuthorityGroup(members, authority, epoch)
        else:
            del self.groups[group]
        return self.stamp(affected, now)

    def update_group(
        self, session, group, epoch, states, *, expected_revision=None, validate_relationships=None
    ):
        """Internal whole-group publication boundary. No client message grants access."""
        record = self.groups.get(group)
        if record is None or record.authority != session or record.epoch != epoch:
            raise ProtocolError("Missing or obsolete group authority", "group_state")
        objects = [self.continuous(key) for key in record.members]

        def validate(obj, state):
            if obj.group != group:
                raise ProtocolError("Object no longer belongs to the group", "group_state")
            self.validate_update(session, obj.identity, state, epoch)

        staged = prepare_states(
            objects,
            states,
            self.revision if expected_revision is None else expected_revision,
            self.revision,
            validate,
            validate_relationships,
        )
        now = self.clock()
        for obj, state in staged:
            obj.state = state
        return self.stamp(objects, now)

    def remove(self, session):
        batches = []
        for group, record in tuple(self.groups.items()):
            if record.authority == session:
                batches.append(self.set_group(group, record.members))
        identity = self.avatars.pop(session, None)
        if identity is not None:
            del self.objects[identity]
            self.stamp([])
        return identity, batches
