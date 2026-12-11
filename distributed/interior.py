"""Canonical room motion and deterministic task execution, without graphics imports."""

import heapq
import json
import math
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path

from game.building_definitions import BUILDINGS
from game.building_package import package_for
from game.pedestrian import INDOOR, MAX_INPUT_STEPS, STEP, Intent, LevelSpace, State, step
from game.pilot_limits import PILOT_RADIUS, PILOT_WALK_SPEED
from game.spatial import ZERO, EntityPose, room_frame, yaw

from .characters import load_characters
from .protocol import ProtocolError

PROJECTION = Path(__file__).with_name("interior_projection.json")
ACTOR_CONFIG = Path(__file__).with_name("autonomous_characters.json")
INTERVAL = 0.05
WALL_INSET = 0.45
CLEARANCE = 0.01
SUBSTEPS = round(INTERVAL / STEP)


def load_configuration():
    configured = package_for()
    room = configured[0]["room"] if configured else json.loads(PROJECTION.read_text())
    actors = json.loads(ACTOR_CONFIG.read_text())
    if room["version"] != 1 or actors["version"] != 1:
        raise ValueError("Unsupported interior configuration")
    if set(room["markers"]) != set(BUILDINGS[room["building"]].activities):
        raise ValueError("Interior projection markers differ from building definition")
    characters = load_characters()
    seen = set()
    for code, config in actors["actors"].items():
        character = characters[code]
        if (
            character.kind != "ai"
            or character.id != config["character_id"]
            or config["entity"] in seen
            or config["building"] != room["building"]
            or config["spawn"] not in room["markers"]
            or config["asset"] != Path(BUILDINGS[room["building"]].actor_asset).stem
            or not 0 < config["speed"] <= PILOT_WALK_SPEED
        ):
            raise ValueError("Invalid autonomous actor catalog")
        seen.add(config["entity"])
    return room, actors["actors"]


def planar(point):
    return point[0], point[2]


def expanded(bounds, padding):
    (x0, z0), (x1, z1) = map(planar, bounds)
    return (x0 - padding, z0 - padding), (x1 + padding, z1 + padding)


def intersects(start, end, box):
    """Test a closed segment against a closed obstacle rectangle."""
    enter, leave = 0.0, 1.0
    for origin, target, low, high in zip(start, end, *box, strict=True):
        delta = target - origin
        if not delta:
            if not low <= origin <= high:
                return False
            continue
        near, far = sorted(((low - origin) / delta, (high - origin) / delta))
        enter, leave = max(enter, near), min(leave, far)
        if enter > leave:
            return False
    return True


class Navigation:
    def __init__(self, projection):
        self.room = projection
        self.floor = expanded(projection["floor"], -WALL_INSET)
        self.height = projection["floor"][1][1]
        self.obstacles = tuple(
            expanded(bounds, PILOT_RADIUS) for bounds in projection["obstacles"].values()
        )
        self.waypoints = tuple(
            (x, z)
            for (x0, z0), (x1, z1) in (
                expanded(bounds, PILOT_RADIUS + CLEARANCE)
                for bounds in projection["obstacles"].values()
            )
            for x in (x0, x1)
            for z in (z0, z1)
            if self.clear((x, z), (x, z))
        )
        self.markers = {
            name: planar(point)
            for name, point in projection["markers"].items()
            if self.clear(planar(point), planar(point))
        }
        self.entry = planar(projection["entry"])
        if not self.clear(self.entry, self.entry):
            raise ValueError("Interior spawn has no clearance")

    def clear(self, start, end):
        return all(
            all(
                low <= coordinate <= high
                for coordinate, low, high in zip(point, *self.floor, strict=True)
            )
            for point in (start, end)
        ) and not any(intersects(start, end, box) for box in self.obstacles)

    def route(self, start, target):
        end = self.markers.get(target)
        if end is None:
            return None
        points = (start, end, *self.waypoints)
        frontier = [(0.0, 0, ())]
        visited = set()
        while frontier:
            distance, index, path = heapq.heappop(frontier)
            if index == 1:
                return path
            if index in visited:
                continue
            visited.add(index)
            origin = points[index]
            for candidate, point in enumerate(points):
                if candidate not in visited and self.clear(origin, point):
                    heapq.heappush(
                        frontier, (distance + math.dist(origin, point), candidate, (*path, point))
                    )
        return None


@dataclass
class Pedestrian:
    identity: str
    asset: str
    point: tuple
    yaw: float
    epoch: int = 0
    session: str | None = None
    grant: str | None = None
    revision: int = 0
    sequence: int = 0
    moving: bool = False
    conversation_hold: bool = False
    activity: str = "idle"
    target: str = "none"
    task: int = 0
    outcome: str = "none"
    route: tuple = field(default_factory=tuple)
    available: tuple = field(default_factory=tuple)

    linear_velocity: tuple = ZERO
    angular_velocity: tuple = ZERO
    tick: int = 0
    control_generation: int = 0
    applied_step: int = 0
    applied_tick: int = 0
    inputs: deque = field(default_factory=deque)

    def fence_controls(self):
        self.control_generation += 1
        self.inputs.clear()
        self.applied_step = self.applied_tick = 0
        self.linear_velocity = self.angular_velocity = ZERO
        self.moving = False

    def pose(self, frame_id, height, time_ms):
        return EntityPose(
            self.identity,
            frame_id,
            (self.point[0], height, self.point[1]),
            yaw(self.yaw),
            self.linear_velocity,
            self.angular_velocity,
            model_id="pedestrian",
            tick=self.tick,
            time_ms=time_ms,
            revision=self.revision,
            authority_epoch=self.epoch,
            model_state={"moving": self.moving, "grounded": True},
        )

    def wire(self, frame_id, height, time_ms):
        pose = self.pose(frame_id, height, time_ms)
        return dict(
            id=self.identity,
            asset=self.asset,
            position=list(pose.position_m),
            yaw=self.yaw,
            tick=pose.tick,
            linear_velocity=list(pose.linear_velocity_mps),
            angular_velocity=list(pose.angular_velocity_radps),
            epoch=pose.authority_epoch,
            revision=pose.revision,
            sequence=self.sequence,
            moving=self.moving,
            held=self.conversation_hold,
            control_generation=self.control_generation,
            applied_step=self.applied_step,
            applied_tick=self.applied_tick,
            activity=self.activity,
            target=self.target,
            task=self.task,
            outcome=self.outcome,
            available=list(self.available),
        )


class Interior:
    """One approved zone, with server-owned pedestrians and autonomous executive state."""

    def __init__(self, projection, configs):
        self.projection = projection
        self.building = projection["building"]
        self.zone = projection["zone"]
        self.frame_id = room_frame(self.building, self.zone)
        self.navigation = Navigation(projection)
        self.control_rejections = deque(maxlen=64)
        self.space = LevelSpace(self.navigation.height, self.navigation.clear)
        self.configs = {row["asset"]: row for row in configs.values()}
        self.policies = {
            asset: replace(INDOOR, walk_speed=config["speed"])
            for asset, config in self.configs.items()
        }
        self.actors = {}
        for config in self.configs.values():
            spawn = self.navigation.markers.get(config["spawn"])
            if spawn is None:
                raise ValueError("Autonomous spawn has no clearance")
            actor = Pedestrian(
                config["entity"],
                config["asset"],
                spawn,
                0.0,
                activity="stopped",
                target=config["spawn"],
            )
            self.actors[actor.identity] = actor
        self.sessions = {}
        self.revision = 0

    def touch(self, actor):
        self.revision += 1
        actor.revision = self.revision

    def bind(self, actor, session, grant):
        actor.session, actor.grant = session, grant
        actor.sequence = actor.tick = 0
        actor.fence_controls()
        self.sessions[session] = actor
        self.touch(actor)
        return actor

    def admit_actor(self, character, asset, session, grant):
        config = self.configs.get(asset)
        if config is None or config["character_id"] != character:
            raise ProtocolError("Character has no authorized indoor avatar", "unsupported_asset")
        actor = self.actors[config["entity"]]
        if actor.session is not None or session in self.sessions:
            raise ProtocolError("Indoor character already controlled", "character_in_use")
        actor.epoch += 1
        actor.activity, actor.outcome = "reassessing", "none"
        actor.available = self.destinations(actor)
        return self.bind(actor, session, grant)

    def prepare_enter(self, identity, asset, epoch):
        direction = self.projection["direction"]
        actor = Pedestrian(
            identity, asset, self.navigation.entry, math.atan2(direction[0], direction[2]), epoch
        )
        if not self.navigation.clear(actor.point, actor.point):
            raise ProtocolError("Indoor portal placement is obstructed", "building_blocked")
        return actor

    def enter(self, session, grant, identity, asset, epoch):
        return self.bind(self.prepare_enter(identity, asset, epoch), session, grant)

    def leave(self, session):
        actor = self.sessions.pop(session, None)
        if actor is None:
            return
        actor.conversation_hold = False
        actor.fence_controls()
        if actor.identity in self.actors:
            actor.epoch += 1
            actor.session = actor.grant = None
            actor.route = actor.available = ()
            actor.moving = False
            actor.activity, actor.outcome = "stopped", "controller_unavailable"
        self.touch(actor)

    def command(self, session, value, now):
        actor = self.sessions.get(session)
        if actor is None or value["building"] != self.building or value["zone"] != self.zone:
            raise ProtocolError("Control is outside the indoor zone", "interior_scope")
        if value["epoch"] != actor.epoch or value["grant"] != actor.grant:
            raise ProtocolError("Obsolete indoor control binding", "obsolete_epoch")
        if value["request"] <= actor.sequence:
            return
        autonomous = actor.identity in self.actors
        if autonomous != (value["type"] == "interior_intent"):
            raise ProtocolError("Wrong indoor controller type", "interior_control")
        if autonomous:
            actor.sequence = value["request"]
            if not actor.conversation_hold:
                self.intent(actor, value["target"])
                self.touch(actor)
            return
        if value["control_generation"] != actor.control_generation or actor.conversation_hold:
            self.control_rejections.append(
                {
                    "reason": "reserved" if actor.conversation_hold else "stale_generation",
                    "client_generation": value["control_generation"],
                    "coordinator_generation": actor.control_generation,
                    "pending_steps": len(actor.inputs),
                    "applied_step": actor.applied_step,
                }
            )
            return
        first = value["first_step"]
        queued_until = actor.applied_step + len(actor.inputs)
        controls = value["inputs"]
        last = first + len(controls) - 1
        if first > queued_until + 1 or last > actor.applied_step + MAX_INPUT_STEPS:
            raise ProtocolError("Invalid pedestrian input window", "interior_input_window")
        anchor = max(0, queued_until - first + 1)
        actor.inputs.extend(Intent(*axes) for axes in controls[anchor:])
        actor.sequence = value["request"]

    def destinations(self, actor):
        return tuple(
            name
            for name in self.navigation.markers
            if self.navigation.route(actor.point, name) is not None
        )

    def intent(self, actor, target):
        if actor.activity in ("planning", "moving"):
            return
        actor.target, actor.task = target, actor.task + 1
        actor.outcome = "none"
        if target == "wait":
            actor.activity = "waiting"
            return
        actor.activity = "planning"

    def tick(self, now, available, steps=SUBSTEPS):
        before = self.revision
        for session, actor in self.sessions.items():
            if not available(session) or actor.conversation_hold:
                continue
            prior = (actor.point, actor.yaw, actor.activity, actor.moving, actor.applied_step)
            for _ in range(steps):
                actor.tick += 1
                if actor.identity in self.actors:
                    self.step_actor(actor)
                elif actor.inputs:
                    self.integrate(actor, actor.inputs.popleft())
                    actor.applied_step += 1
                    actor.applied_tick = actor.tick
                    actor.activity = "moving" if actor.moving else "idle"
                else:
                    actor.moving = False
                    actor.activity = "idle"
            if prior != (actor.point, actor.yaw, actor.activity, actor.moving, actor.applied_step):
                self.touch(actor)
        return self.revision != before

    def integrate(self, actor, intent, policy=INDOOR):
        prior = actor.point
        heading = actor.yaw
        state = State((prior[0], self.navigation.height, prior[1]), heading, actor.linear_velocity)
        result = step(state, intent, self.space, policy)
        actor.point = result.position[::2]
        actor.yaw = result.heading
        actor.linear_velocity = result.velocity
        actor.angular_velocity = (0.0, math.remainder(actor.yaw - heading, math.tau) / STEP, 0.0)
        actor.moving = prior != actor.point

    def step_actor(self, actor):
        if actor.activity == "planning":
            route = self.navigation.route(actor.point, actor.target)
            if route is None:
                actor.activity, actor.outcome = "failed", "unreachable"
                actor.available = self.destinations(actor)
            else:
                actor.route = route
                actor.activity = "moving"
            return
        if actor.activity != "moving":
            return
        end = actor.route[0]
        policy = self.policies[actor.asset]
        self.integrate(actor, Intent(advance=1, waypoint=end), policy)
        if actor.point == end:
            actor.route = actor.route[1:]
            if not actor.route:
                actor.fence_controls()
                actor.activity, actor.outcome = "arrived", "arrived"
                actor.available = self.destinations(actor)
        elif not actor.moving:
            actor.route = ()
            actor.fence_controls()
            actor.activity, actor.outcome = "failed", "blocked"
            actor.available = self.destinations(actor)

    def rows(self, time_ms=0):
        return [
            actor.wire(self.frame_id, self.navigation.height, time_ms)
            for actor in (
                *self.actors.values(),
                *(actor for actor in self.sessions.values() if actor.identity not in self.actors),
            )
        ]
