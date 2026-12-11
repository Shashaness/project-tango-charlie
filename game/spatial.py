"""Versioned local-metric reference frames and physical pose records."""

import math
import re
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from types import MappingProxyType

VERSION = 1
MAX_DEPTH = 16
REGIONAL = "arrival:regional"
IDENTITY = (0.0, 0.0, 0.0, 1.0)
ZERO = (0.0, 0.0, 0.0)


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", value):
        raise ValueError("Invalid spatial identifier")


def vector(value, size=3):
    if (
        not isinstance(value, (list, tuple))
        or len(value) != size
        or any(
            type(component) not in (int, float) or not math.isfinite(component)
            for component in value
        )
    ):
        raise ValueError("Invalid spatial vector")
    return tuple(float(component) for component in value)


def quaternion(value):
    value = vector(value, 4)
    norm = math.hypot(*value)
    if abs(norm - 1) >= 0.002:
        raise ValueError("Spatial orientation must be normalized XYZW")
    return tuple(component / norm for component in value)


def yaw(radians):
    return (0.0, math.sin(radians / 2), 0.0, math.cos(radians / 2))


def multiply(left, right):
    x, y, z, w = left
    a, b, c, d = right
    return (
        w * a + x * d + y * c - z * b,
        w * b - x * c + y * d + z * a,
        w * c + x * b - y * a + z * d,
        w * d - x * a - y * b - z * c,
    )


def inverse_rotation(q):
    return (-q[0], -q[1], -q[2], q[3])


@dataclass(frozen=True)
class RigidTransform:
    translation: tuple = ZERO
    rotation: tuple = IDENTITY

    def __post_init__(self):
        object.__setattr__(self, "translation", vector(self.translation))
        object.__setattr__(self, "rotation", quaternion(self.rotation))

    def direction(self, value):
        return multiply(
            multiply(self.rotation, (*vector(value), 0)), inverse_rotation(self.rotation)
        )[:3]

    def position(self, value):
        return vector(tuple(a + b for a, b in zip(self.translation, self.direction(value))))

    def orientation(self, value):
        return quaternion(multiply(self.rotation, quaternion(value)))

    def compose(self, child):
        return RigidTransform(self.position(child.translation), self.orientation(child.rotation))

    def inverse(self):
        rotation = RigidTransform(rotation=inverse_rotation(self.rotation))
        return RigidTransform(
            rotation.direction(tuple(-v for v in self.translation)), rotation.rotation
        )


@dataclass(frozen=True)
class Frame:
    identity: str
    namespace: str
    parent: str | None
    source: str
    transform: RigidTransform | None = None
    representation: str = "cartesian"
    classification: str = "static"
    associated_entity: str | None = None
    anchor: str | None = None
    revision: int = 1
    units: str = "m"
    axes: str = "Y-up,+Z-forward,right-handed,XYZW"
    clock: str = "world-monotonic-ms"
    schema: int = VERSION

    def __post_init__(self):
        key(self.identity)
        key(self.namespace)
        for value in (
            self.identity,
            self.namespace,
            self.parent,
            self.associated_entity,
            self.anchor,
        ):
            if value is not None:
                key(value)
        if (
            not isinstance(self.source, str)
            or not self.source
            or type(self.schema) is not int
            or self.schema != VERSION
            or type(self.revision) is not int
            or self.revision < 1
            or self.representation not in {"namespace", "cartesian"}
            or self.classification not in {"static", "moving"}
            or self.units != "m"
            or self.axes != "Y-up,+Z-forward,right-handed,XYZW"
            or self.clock != "world-monotonic-ms"
            or (self.transform is not None and not isinstance(self.transform, RigidTransform))
            or ((self.parent is None) != (self.representation == "namespace"))
            or (self.transform is not None and self.classification == "moving")
        ):
            raise ValueError("Unsupported frame definition")


class FrameRegistry:
    def __init__(self, frames):
        indexed = {}
        for frame in frames:
            if frame.identity in indexed:
                raise ValueError("Duplicate spatial frame")
            indexed[frame.identity] = frame
        self.frames = MappingProxyType(indexed)
        for frame in indexed.values():
            chain = self.chain(frame.identity)
            if (
                len(chain) > 1
                and chain[1].representation == "cartesian"
                and frame.classification == "static"
                and frame.transform is None
            ):
                raise ValueError("Static metric edge requires a transform")
            if any(parent.namespace != frame.namespace for parent in chain):
                raise ValueError("Parent belongs to another namespace")

    def frame(self, identity):
        try:
            return self.frames[identity]
        except (KeyError, TypeError) as error:
            raise ValueError("Unknown spatial frame") from error

    def chain(self, identity):
        chain, seen = [], set()
        while identity is not None:
            if identity in seen or len(chain) >= MAX_DEPTH:
                raise ValueError("Spatial frame cycle or hierarchy too deep")
            seen.add(identity)
            frame = self.frame(identity)
            chain.append(frame)
            identity = frame.parent
        return chain

    def transform(self, source, target):
        source_chain, target_chain = self.chain(source), self.chain(target)
        common = None
        while source_chain and target_chain and source_chain[-1] == target_chain[-1]:
            common = source_chain.pop()
            target_chain.pop()
        if common is None:
            raise ValueError("Spatial frames have no common ancestor")
        if common.representation != "cartesian":
            raise ValueError("A namespace has no metric transform")

        def to_common(chain):
            result = RigidTransform()
            for frame in chain:
                if frame.classification != "static" or frame.transform is None:
                    raise ValueError("A moving or undefined frame edge cannot be composed")
                result = frame.transform.compose(result)
            return result

        return to_common(target_chain).inverse().compose(to_common(source_chain))

    def descriptor(self):
        return [asdict(self.frames[name]) for name in sorted(self.frames)]

    def validate_pose(self, pose):
        if self.frame(pose.frame_id).representation != "cartesian":
            raise ValueError("A physical pose needs a metric frame")
        if any(frame.associated_entity == pose.entity_id for frame in self.chain(pose.frame_id)):
            raise ValueError("Entity pose depends on a frame it owns")
        return pose

    def reexpress(self, pose, target):
        self.validate_pose(pose)
        transform = self.transform(pose.frame_id, target)
        return self.validate_pose(
            replace(
                pose,
                frame_id=target,
                position_m=transform.position(pose.position_m),
                orientation_xyzw=transform.orientation(pose.orientation_xyzw),
                linear_velocity_mps=transform.direction(pose.linear_velocity_mps),
                angular_velocity_radps=transform.direction(pose.angular_velocity_radps),
            )
        )


@dataclass(frozen=True)
class EntityPose:
    entity_id: str
    frame_id: str
    position_m: tuple
    orientation_xyzw: tuple = IDENTITY
    linear_velocity_mps: tuple = ZERO
    angular_velocity_radps: tuple = ZERO
    model_id: str = "fixed"
    tick: int = 0
    time_ms: int = 0
    revision: int = 0
    authority_epoch: int = 0
    model_version: int = 1
    model_state: dict = field(default_factory=dict)
    attachment: None = None
    schema: int = VERSION

    def __post_init__(self):
        for value in (self.entity_id, self.frame_id, self.model_id):
            key(value)
        for name in ("position_m", "linear_velocity_mps", "angular_velocity_radps"):
            object.__setattr__(self, name, vector(getattr(self, name)))
        object.__setattr__(self, "orientation_xyzw", quaternion(self.orientation_xyzw))
        if (
            any(
                type(v) is not int or v < 0
                for v in (self.tick, self.time_ms, self.revision, self.authority_epoch)
            )
            or type(self.schema) is not int
            or self.schema != VERSION
            or (type(self.model_version) is not int or self.model_version < 1)
            or self.attachment is not None
            or not isinstance(self.model_state, dict)
        ):
            raise ValueError("Unsupported pose state or attachment")
        object.__setattr__(self, "model_state", deepcopy(self.model_state))

    def record(self):
        return asdict(self)


def room_frame(building, zone):
    return f"arrival:{building}:{zone}"


def arrival_frames(buildings, projection, catalog):
    frames = [
        Frame("arrival", "arrival", None, "Arrival manifest", representation="namespace"),
        Frame(REGIONAL, "arrival", "arrival", "Arrival manifest coordinates"),
    ]
    building = buildings[projection["building"]]
    frames.append(
        Frame(
            room_frame(building.identity, projection["zone"]),
            "arrival",
            REGIONAL,
            "Approved building placement and room projection",
            RigidTransform(building.position, yaw(math.radians(building.yaw))),
            associated_entity=building.identity,
            anchor=building.entrance,
            revision=projection["version"],
        )
    )
    for identity, row in catalog.items():
        if stations := row.get("stations"):
            vehicle = f"arrival:{identity}"
            frames.append(
                Frame(
                    vehicle,
                    "arrival",
                    REGIONAL,
                    "Vehicle pose",
                    classification="moving",
                    associated_entity=identity,
                )
            )
            for station in stations:
                frames.append(
                    Frame(
                        f"{vehicle}:{station['id']}",
                        "arrival",
                        vehicle,
                        "Approved station projection",
                        RigidTransform(station["position"], station["orientation"]),
                        associated_entity=identity,
                        anchor=station["id"],
                    )
                )
    return FrameRegistry(frames)


def legacy_regional_pose(entity_id, state, *, model_id="fixed", revision=0, epoch=0, time_ms=0):
    kinematics = {
        "position",
        "orientation",
        "linear_velocity",
        "angular_velocity",
        "tick",
        "sequence",
    }
    return EntityPose(
        entity_id,
        REGIONAL,
        state["position"],
        state["orientation"],
        state.get("linear_velocity", ZERO),
        state.get("angular_velocity", ZERO),
        model_id=model_id,
        tick=state.get("tick", 0),
        time_ms=time_ms,
        revision=revision,
        authority_epoch=epoch,
        model_state={key: value for key, value in state.items() if key not in kinematics},
    )
