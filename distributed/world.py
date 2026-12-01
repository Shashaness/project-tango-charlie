"""Minimal session registry, without game, asset, or renderer imports."""

import math
from dataclasses import dataclass
from enum import Enum
from uuid import uuid4

from .protocol import ProtocolError

PILOT_ASSET = "female_pilot"
MAX_SESSIONS = 16


class Mobility(str, Enum):
    STATIC = "static"
    STATEFUL_STATIC = "stateful_static"
    KINETIC = "kinetic"
    PORTABLE = "portable"
    ARTICULATED = "articulated"
    LOGICAL = "logical"


class Replication(str, Enum):
    MANIFEST = "manifest"
    STATE = "state"
    DERIVED = "derived"
    SUBSCRIBED = "subscribed"


@dataclass
class KineticObject:
    identity: str
    asset: str
    authority: str
    group: str
    state: dict
    mobility: Mobility = Mobility.KINETIC
    replication: Replication = Replication.STATE
    owner: str | None = None
    container: str | None = None

    def wire(self):
        return {
            "id": self.identity,
            "asset": self.asset,
            "authority": self.authority,
            "group": self.group,
            "mobility": self.mobility.value,
            "replication": self.replication.value,
            "state": self.state,
            "owner": self.owner,
            "container": self.container,
        }


class Registry:
    def __init__(self):
        self.objects = {}
        self.avatars = {}

    def register(self, session, asset, slot):
        if asset != PILOT_ASSET:
            raise ProtocolError("Only the approved pilot can be registered", "unsupported_asset")
        if session in self.avatars:
            raise ProtocolError("Session already has a demo avatar", "already_registered")
        identity = f"avatar:{uuid4().hex}"
        yaw = math.pi if slot % 2 else 0
        initial = {
            "sequence": 0,
            "tick": 0,
            "clip": "Idle",
            "position": [230 + 4 * (slot // 2), 0, 2998 + 5 * (slot % 2)],
            "orientation": [0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
            "linear_velocity": [0, 0, 0],
            "angular_velocity": [0, 0, 0],
        }
        obj = KineticObject(identity, asset, session, identity, initial)
        self.objects[identity] = obj
        self.avatars[session] = identity
        return obj

    def update(self, session, identity, state):
        obj = self.objects.get(identity)
        if obj is None:
            raise ProtocolError("Unknown object", "unknown_object")
        if obj.authority != session:
            raise ProtocolError("Session lacks simulation authority", "unauthorized")
        if state["sequence"] <= obj.state["sequence"] or state["tick"] < obj.state["tick"]:
            raise ProtocolError("Stale sequence or simulation tick", "stale_update")
        obj.state = state

    def remove(self, session):
        identity = self.avatars.pop(session, None)
        if identity is not None:
            del self.objects[identity]
        return identity
