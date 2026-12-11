"""Authoritative in-memory object records and transactional simulation grants."""

import math
import time
from copy import deepcopy
from dataclasses import dataclass, replace
from uuid import uuid4

from game.building_definitions import BUILDINGS
from game.building_package import package_for
from game.pilot_limits import PILOT_EYE_HEIGHT
from game.spatial import legacy_regional_pose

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
from .protocol import ProtocolError, identifier, kinematic_state, vehicle_state
from .protocol import state as validate_motion
from .stations import (
    chassis_bounds,
    exit_positions,
    multiply,
    parked,
    reachable,
    station_for,
    transform,
)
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
    occupancy: dict | None = None
    quarantined: bool = False
    building: str | None = None

    @property
    def identity(self):
        return self.definition["id"]

    def regional_pose(self):
        """Adapt the regional registry. A parked building row is return metadata."""
        if self.building or self.definition["mobility"] == Mobility.LOGICAL:
            return None
        model = "kinematic" if self.definition["replication"] == Replication.CONTINUOUS else "fixed"
        if self.definition.get("stations"):
            model = "wheeled"
        elif self.definition["asset"] == PILOT_ASSET:
            model = "seated" if self.occupancy else "pedestrian"
        return legacy_regional_pose(
            self.identity,
            self.state
            if "position" in self.state
            else {key: self.definition[key] for key in ("position", "orientation")},
            model_id=model,
            revision=self.revision,
            epoch=self.epoch,
            time_ms=self.time_ms,
        )

    def wire(self):
        return (
            self.definition
            | ({"occupancy": self.occupancy} if self.occupancy else {})
            | ({"quarantined": True} if self.quarantined else {})
            | ({"building": self.building} if self.building else {})
            | {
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
        )


@dataclass(frozen=True)
class AuthorityGroup:
    members: tuple
    authority: str | None
    epoch: int


@dataclass(frozen=True)
class RecoveryLocation:
    position: tuple
    orientation: tuple


def initial_kinematics(position, orientation):
    return {
        "sequence": 0,
        "tick": 0,
        "position": position,
        "orientation": orientation,
        "linear_velocity": [0, 0, 0],
        "angular_velocity": [0, 0, 0],
    }


def initial_motion(position, orientation):
    return initial_kinematics(position, orientation) | {"clip": "Idle"}


class Registry:
    def __init__(
        self,
        catalog=None,
        clock=time.monotonic,
        *,
        collision=None,
        spawns=None,
        spawn_overrides=None,
        recovery=False,
    ):
        catalog = load_catalog()[1] if catalog is None else catalog
        self.clock = clock
        self.spawns = list(load_spawns() if spawns is None else spawns)
        self.spawn_headings = {}
        for slot, (position, heading) in (spawn_overrides or {}).items():
            self.spawns[slot] = list(position)
            self.spawn_headings[slot] = heading
        self.collision = CollisionWorld(load_collision()) if collision is None else collision
        self.revision = 0
        self.objects = {
            identity: WorldObject(
                deepcopy(row),
                initial_kinematics(row["position"], row["orientation"])
                if row["replication"] == Replication.CONTINUOUS
                else deepcopy(row["initial"]),
            )
            for identity, row in catalog.items()
        }
        for obj in self.objects.values():
            if stations := obj.definition.get("stations"):
                station = stations[0]
                obj.state.update(
                    steering=0.0,
                    wheel_spin=[0.0] * 4,
                    wheel_heights=station["running_gear"]["heights"],
                    parking_brake=obj.definition["initial"]["parking_brake"],
                    supported=station["supported"],
                )
        if "hangar-jeep" in self.objects and self.objects["hangar-jeep"].definition.get("stations"):
            self.collision.dynamic_vehicle_bounds = self.jeep_bounds
        self._jeep_pose = self._jeep_bounds = None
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

    def jeep_bounds(self):
        jeep = self.objects["hangar-jeep"]
        pose = tuple(jeep.state["position"] + jeep.state["orientation"])
        if self._jeep_pose != pose:
            self._jeep_bounds = chassis_bounds(
                jeep.state, jeep.definition["stations"][0]["running_gear"]
            )
            self._jeep_pose = pose
        return self._jeep_bounds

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
        orientation = yaw_quaternion(self.spawn_headings.get(slot, 180 if slot % 2 else 0))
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
        return self.safe_location_point(location.position)

    def safe_location_point(self, point):
        try:
            self.collision.validate_spawn(point, self.collision_state)
        except InvalidCollision:
            return False
        return True

    def remember_location(self, character, obj):
        if (
            self.recovery is None
            or not obj.supported
            or obj.occupancy is not None
            or obj.building is not None
        ):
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
        if obj.authority != session or session is None:
            raise ProtocolError("Session lacks simulation authority", "unauthorized")
        if obj.epoch != epoch:
            raise ProtocolError("Obsolete authority epoch", "obsolete_epoch")
        if obj.occupancy:
            raise ProtocolError("Station movement is disabled", "station_movement_disabled")
        if obj.definition["lifetime"] == Lifetime.SESSION:
            validate_motion(state)
        elif obj.definition.get("stations"):
            vehicle_state(state)
        else:
            kinematic_state(state)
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
                or obj.occupancy is not None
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

    def occupant(self, session):
        avatar = self.objects.get(self.avatars.get(session))
        return avatar.occupancy if avatar is not None else None

    def prepare_building(self, session, value):
        avatar = self.objects.get(self.avatars.get(session))
        building = BUILDINGS.get(value["building"])
        if building is None or building.identity not in self.objects:
            raise ProtocolError("Unknown building", "unknown_building")
        if avatar is None or avatar.epoch != value["epoch"]:
            raise ProtocolError("Obsolete character binding", "obsolete_epoch")
        entering = value["entering"]
        if (
            avatar.occupancy
            or (entering and (avatar.building or avatar.authority != session))
            or (not entering and avatar.building != building.identity)
        ):
            raise ProtocolError(
                "Building transition conflicts with current location", "building_binding"
            )
        destination = list(building.exit_position)
        if not self.safe_location_point(destination):
            raise ProtocolError("Exterior doorway is obstructed", "building_blocked")
        configured = package_for(building.identity)
        if entering:
            feet = avatar.state["position"]
            approach = configured[0]["outside_approach"] if configured else destination
            eye = [feet[0], feet[1] + PILOT_EYE_HEIGHT, feet[2]]
            plane = configured[0]["portal_plane"] if configured else building.door_center
            outward = sum((feet[i] - plane[i]) * (destination[i] - plane[i]) for i in (0, 2))
            if (
                outward <= 0
                or not avatar.supported
                or math.dist(eye, building.door_center) > building.reach
                or not self.safe_location_point(feet)
                or (configured and math.dist(feet, approach) > building.reach)
                or not self.collision.path_clear([feet, approach], self.collision_state)
            ):
                raise ProtocolError("Approach the exterior door on foot", "building_unreachable")
        now = self.clock()
        exit_yaw = configured[0]["exit_yaw"] if configured else building.yaw + 90
        state = avatar.state if entering else initial_motion(destination, yaw_quaternion(exit_yaw))
        return replace(
            avatar,
            state=state,
            building=building.identity if entering else None,
            epoch=avatar.epoch + 1,
            revision=self.revision + 1,
            time_ms=int(now * 1000),
            authority=None if entering else session,
            activity=Activity.INACTIVE if entering else Activity.ACTIVE,
            supported=True,
            unsupported_ticks=0,
            motion_budget=None if entering else MotionBudget(now, now, destination[1]),
        )

    def prepare_station(self, session, character, value):
        avatar = self.objects.get(self.avatars.get(session))
        if avatar is None or avatar.epoch != value["epoch"]:
            raise ProtocolError("Stale character binding", "obsolete_epoch")
        vehicle = self.objects.get(value["object_id"])
        if vehicle is None:
            raise ProtocolError("Unknown station object", "unknown_station")
        station = station_for(vehicle, value["station_id"])
        entering = value["type"] == "station_enter"
        if entering and vehicle.occupancy:
            raise ProtocolError("Station already occupied", "station_occupied")
        if vehicle.revision != value["revision"]:
            raise ProtocolError("Stale station revision", "stale_transaction")
        current = avatar.occupancy
        if entering:
            if current or avatar.authority != session or vehicle.authority or vehicle.group:
                raise ProtocolError("Conflicting authority binding", "station_conflict")
        elif (
            current is None
            or current != vehicle.occupancy
            or (
                current["object_id"],
                current["station_id"],
                current["session"],
                current["character"],
            )
            != (vehicle.identity, station["id"], session, character)
            or vehicle.authority != session
        ):
            raise ProtocolError("Character does not occupy this station", "station_not_occupied")
        if not parked(self, vehicle, station):
            raise ProtocolError("Station requires a supported parked vehicle", "station_unsafe")
        now = self.clock()
        if entering:
            if not reachable(self, vehicle, station, avatar):
                raise ProtocolError(
                    "Station is out of reach or approach is blocked", "station_unreachable"
                )
            occupancy = dict(
                object_id=vehicle.identity,
                station_id=station["id"],
                avatar=avatar.identity,
                character=character,
                session=session,
                grant=uuid4().hex,
            )
            pose = initial_motion(
                transform(vehicle.state, station["position"]),
                multiply(vehicle.state["orientation"], station["orientation"]),
            )
            return self.station_rows(vehicle, avatar, occupancy, pose, None, session, now)
        position = next(exit_positions(self, vehicle, station, avatar), None)
        if position is None:
            raise ProtocolError("No supported clear station exit", "station_unsafe_exit")
        pose = initial_motion(position, avatar.state["orientation"])
        return self.station_rows(vehicle, avatar, None, pose, session, None, now)

    def station_rows(self, vehicle, avatar, occupancy, pose, walker, driver, now):
        revision = self.revision + 1
        timestamp = int(now * 1000)
        return (
            replace(
                vehicle,
                occupancy=occupancy,
                state=vehicle.state | {"sequence": 0, "tick": 0} if driver else vehicle.state,
                authority=driver,
                epoch=vehicle.epoch + 1,
                revision=revision,
                time_ms=timestamp,
            ),
            replace(
                avatar,
                occupancy=occupancy,
                authority=walker,
                epoch=avatar.epoch + 1,
                state=pose,
                revision=revision,
                time_ms=timestamp,
                activity=Activity.ACTIVE if walker else Activity.INACTIVE,
                supported=walker is not None,
                unsupported_ticks=0,
                motion_budget=MotionBudget(now, now, pose["position"][1]) if walker else None,
            ),
        )

    def prepare_vehicle_update(self, session, character, value):
        vehicle = self.continuous(value["object_id"])
        avatar = self.objects.get(self.avatars.get(session))
        occupancy = vehicle.occupancy
        if (
            occupancy is None
            or avatar is None
            or avatar.occupancy != occupancy
            or avatar.authority is not None
            or vehicle.authority != session
            or occupancy["session"] != session
            or occupancy["character"] != character
        ):
            raise ProtocolError("Session lacks driver authority", "unauthorized")
        if occupancy["grant"] != value["grant"]:
            raise ProtocolError("Obsolete driver grant", "obsolete_grant")
        if vehicle.epoch != value["epoch"]:
            raise ProtocolError("Obsolete driver epoch", "obsolete_epoch")
        if value["avatar_id"] != avatar.identity:
            raise ProtocolError("Expected the current occupied avatar", "vehicle_members")
        state = value["state"]
        vehicle_state(state)
        station = station_for(vehicle, occupancy["station_id"])
        if state["sequence"] <= vehicle.state["sequence"] or state["tick"] <= vehicle.state["tick"]:
            raise ProtocolError("Stale vehicle sequence or tick", "stale_update")
        seat = transform(state, station["position"])
        if not all(self.collision.contains(point) for point in (state["position"], seat)):
            raise ProtocolError("Vehicle or seat outside Arrival coverage", "vehicle_bounds")
        up = transform(state, (0, 1, 0))[1] - state["position"][1]
        if up < 0.5 or abs(state["position"][1] - self.collision.floor(state["position"])) > 20:
            raise ProtocolError("Vehicle outside vertical or attitude bounds", "vehicle_bounds")
        attitude = multiply(state["orientation"], station["orientation"])
        spin = state["angular_velocity"]
        offset = [a - b for a, b in zip(seat, state["position"])]
        x, y, z = spin
        a, b, c = offset
        velocity = [
            v + delta
            for v, delta in zip(
                state["linear_velocity"], (y * c - z * b, z * a - x * c, x * b - y * a)
            )
        ]
        pose = initial_motion(seat, attitude) | {
            "sequence": state["sequence"],
            "tick": state["tick"],
            "linear_velocity": velocity,
            "angular_velocity": spin,
        }
        now = int(self.clock() * 1000)
        revision = self.revision + 1
        return (
            replace(vehicle, state=deepcopy(state), revision=revision, time_ms=now),
            replace(avatar, state=pose, revision=revision, time_ms=now),
        )

    def commit_station(self, objects, revision):
        self.objects = objects
        self.revision = revision

    def abandon_station(self, session):
        occupancy = self.occupant(session)
        if occupancy is None:
            return None
        vehicle = self.objects[occupancy["object_id"]]
        row = replace(
            vehicle,
            occupancy=None,
            quarantined=not parked(self, vehicle, station_for(vehicle, occupancy["station_id"])),
            authority=None,
            epoch=vehicle.epoch + 1,
            revision=self.revision + 1,
            time_ms=int(self.clock() * 1000),
        )
        self.objects[row.identity] = row
        # remove() stamps the avatar removal at exactly this revision.
        return row, occupancy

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
