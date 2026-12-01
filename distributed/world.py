"""Authoritative in-memory object records and transactional simulation grants."""

import time
from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

from .catalog import PILOT_ASSET as PILOT_ASSET
from .catalog import Activity, Lifetime, Mobility, Replication, load_catalog, yaw_quaternion
from .protocol import ProtocolError, identifier
from .protocol import state as validate_motion

MAX_SESSIONS = 16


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
    def __init__(self, catalog=None, clock=time.monotonic):
        catalog = load_catalog()[1] if catalog is None else catalog
        self.clock = clock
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

    def stamp(self, rows):
        self.revision += 1
        timestamp = int(self.clock() * 1000)
        for obj in rows:
            obj.revision, obj.time_ms = self.revision, timestamp
        return tuple(rows)

    def snapshot(self):
        return self.revision, [obj.wire() for obj in self.objects.values()]

    def register(self, session, asset, slot):
        if asset != PILOT_ASSET:
            raise ProtocolError("Only the approved pilot can be registered", "unsupported_asset")
        if session in self.avatars:
            raise ProtocolError("Session already has a demo avatar", "already_registered")
        identity = f"avatar:{uuid4().hex}"
        x, y, z = self.objects["trolley"].definition["position"]
        position = [x + 13 + 4 * (slot // 2), y, z - 3 + 5 * (slot % 2)]
        orientation = yaw_quaternion(180 if slot % 2 else 0)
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
        obj = WorldObject(
            definition,
            initial_motion(position, orientation),
            epoch=1,
            authority=session,
            activity=Activity.ACTIVE,
        )
        self.objects[identity] = obj
        self.avatars[session] = identity
        self.stamp([obj])
        return obj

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
        obj.state, obj.activity = deepcopy(state), Activity(activity)
        self.stamp([obj])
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
        obj.state = deepcopy(state)
        return self.stamp([obj])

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
        return self.stamp(affected)

    def update_group(self, session, group, epoch, states):
        """Internal whole-group publication boundary. No client message grants access."""
        record = self.groups.get(group)
        if record is None or set(states) != set(record.members):
            raise ProtocolError("Expected the complete authority group", "group_state")
        objects = [self.validate_update(session, key, states[key], epoch) for key in record.members]
        for obj in objects:
            obj.state = deepcopy(states[obj.identity])
        return self.stamp(objects)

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
