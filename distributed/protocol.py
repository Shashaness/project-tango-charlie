"""Versioned messages and bounded length-prefixed JSON frames."""

import json
import math
import re
import struct

from game.pedestrian import MAX_INPUT_STEPS

from .characters import uuid_v4

VERSION = 4
MAX_PAYLOAD = 64 * 1024
MAX_DEPTH = 16
MAX_NUMBER = 32
MAX_STRUCTURAL = 32768
STRUCTURAL = re.compile(rb'["\\{}\[\],:]')
HEADER = struct.Struct("!I")
CONVERSATION_TEXT_BYTES = 1024
CONVERSATION_HISTORY = 32
CONVERSATION_CLIENT = {
    "conversation_open",
    "conversation_send",
    "conversation_turn_submit",
    "conversation_close",
}
CONVERSATION_SERVER = {"conversation_state", "conversation_event", "conversation_turn_request"}

CLIPS = {"Idle", "Walk", "Run", "Turn"}
CLIENT_TYPES = {"hello", "register", "update", "resume_motion", "ping", "disconnect"}
CLIENT_TYPES.update(
    (
        "station_enter",
        "station_exit",
        "vehicle_update",
        "building_transition",
        "interior_input",
        "interior_intent",
    )
)

CLIENT_TYPES.update(CONVERSATION_CLIENT)


class ProtocolError(ValueError):
    def __init__(self, message, code="invalid_message"):
        super().__init__(message)
        self.code = code


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def identifier(value):
    require(
        isinstance(value, str)
        and 0 < len(value) <= 80
        and value.isascii()
        and all(c.isalnum() or c in "-_.:" for c in value),
        "Invalid identifier",
    )


def fields(value, names):
    require(isinstance(value, dict) and value.keys() == set(names.split()), f"Expected {names}")


def counter(value):
    require(type(value) is int and 0 <= value <= 2**53 - 1, "Expected a nonnegative counter")


def vector(value, count):
    require(isinstance(value, list) and len(value) == count, "Invalid vector length")
    require(
        all(type(n) in (float, int) and -1e8 <= n <= 1e8 for n in value),
        "Expected finite bounded vector components",
    )


KINEMATIC = "sequence tick position orientation linear_velocity angular_velocity"


def kinematic_state(value, *, pedestrian=False):
    fields(value, KINEMATIC + (" clip" if pedestrian else ""))
    counter(value["sequence"])
    counter(value["tick"])
    for key in ("position", "linear_velocity", "angular_velocity"):
        vector(value[key], 3)
    quat = value["orientation"]
    vector(quat, 4)
    require(abs(math.hypot(*quat) - 1) < 0.002, "Expected a unit XYZW quaternion")


VEHICLE_COMPONENTS = "steering wheel_spin wheel_heights parking_brake supported"


def vehicle_state(value):
    fields(value, f"{KINEMATIC} {VEHICLE_COMPONENTS}")
    kinematic_state({key: value[key] for key in KINEMATIC.split()})
    vector([value["steering"]], 1)
    vector(value["wheel_spin"], 4)
    vector(value["wheel_heights"], 4)
    require(abs(value["steering"]) <= math.pi / 2, "Steering outside component bounds")
    require(all(0 <= x < math.tau for x in value["wheel_spin"]), "Invalid wheel phase")
    require(all(abs(x) <= 5 for x in value["wheel_heights"]), "Invalid suspension height")
    require(
        max(map(abs, value["linear_velocity"])) <= 40, "Vehicle velocity outside component bounds"
    )
    require(
        max(map(abs, value["angular_velocity"])) <= 12,
        "Vehicle angular rate outside component bounds",
    )
    require(
        type(value["supported"]) is bool and type(value["parking_brake"]) is bool,
        "Invalid vehicle flags",
    )


def state(value):
    kinematic_state(value, pedestrian=True)
    require(isinstance(value["clip"], str) and value["clip"] in CLIPS, "Unknown pilot clip")


def station_definition(value):
    fields(
        value,
        "id position orientation entries exits presentation eligibility capabilities policy "
        "authorization reach supported running_gear",
    )
    for key in ("id", "presentation", "eligibility", "authorization"):
        identifier(value[key])
    vector(value["position"], 3)
    vector(value["orientation"], 4)
    require(abs(math.hypot(*value["orientation"]) - 1) < 0.002, "Invalid station quaternion")
    for key in ("entries", "exits"):
        anchors = value[key]
        require(isinstance(anchors, dict) and 0 < len(anchors) <= 8, "Invalid station anchors")
        for name, position in anchors.items():
            identifier(name)
            vector(position, 3)
    require(value["policy"] in ("exclusive", "shared"), "Invalid station policy")
    capabilities(value["capabilities"])
    require(
        type(value["reach"]) in (int, float)
        and 0 < value["reach"] <= 16
        and type(value["supported"]) is bool,
        "Invalid station eligibility parameters",
    )

    gear = value["running_gear"]
    fields(gear, "axles radii heights chassis_low chassis_high exit_speed")
    require(isinstance(gear["axles"], list) and len(gear["axles"]) == 4, "Invalid wheel layout")
    for axle in gear["axles"]:
        vector(axle, 2)
    for key in ("radii", "heights"):
        vector(gear[key], 4)
    for key in ("chassis_low", "chassis_high"):
        vector(gear[key], 3)
    vector([gear["exit_speed"]], 1)
    require(
        0 < gear["exit_speed"] <= 1 and all(0 < r <= 2 for r in gear["radii"]),
        "Invalid running gear dimensions",
    )


def capabilities(value):
    require(isinstance(value, list) and len(value) <= 16, "Invalid capabilities")
    for capability in value:
        identifier(capability)
    require(len(set(value)) == len(value), "Repeated capability")


def occupancy(value):
    fields(value, "object_id station_id avatar character session grant")
    for item in value.values():
        identifier(item)


def compatibility(value):
    fields(
        value,
        "definition definition_revision layout_sha256 coordinates asset_contract "
        "catalog_revision protocol simulation",
    )
    identifier(value["definition"])
    for key in ("definition_revision", "asset_contract", "protocol"):
        counter(value[key])
    for key in ("layout_sha256", "catalog_revision"):
        digest = value[key]
        require(
            isinstance(digest, str)
            and len(digest) == 64
            and all(c in "0123456789abcdef" for c in digest),
            "Invalid descriptor hash",
        )
    fields(value["coordinates"], "up units rotation forward orientation")
    fields(value["simulation"], "pilot_revision tick_hz profile")
    for key in ("pilot_revision", "tick_hz"):
        counter(value["simulation"][key])
    identifier(value["simulation"]["profile"])
    for axis in value["coordinates"].values():
        require(isinstance(axis, str) and 0 < len(axis) <= 24, "Invalid coordinate convention")


def safe_text(value, maximum):
    return (
        isinstance(value, str)
        and len(value) <= maximum
        and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)
    )


def object_record(value):
    require(isinstance(value, dict), "Expected object record")
    extras = "".join(
        f" {key}" for key in ("stations", "occupancy", "quarantined", "building") if key in value
    )
    fields(
        value,
        "id asset label position orientation bounds parent mobility replication "
        "lifetime capabilities initial authority group state revision epoch activity "
        "time_ms owner container" + extras,
    )
    for key in ("id", "asset", "mobility", "replication", "lifetime", "activity"):
        identifier(value[key])
    for key in ("authority", "group", "owner", "container", "parent"):
        if value[key] is not None:
            identifier(value[key])
    for key in ("revision", "epoch", "time_ms"):
        counter(value[key])
    vector(value["position"], 3)
    vector(value["orientation"], 4)
    require(abs(math.hypot(*value["orientation"]) - 1) < 0.002, "Invalid object quaternion")
    if value["bounds"] is not None:
        require(isinstance(value["bounds"], list) and len(value["bounds"]) == 2, "Invalid bounds")
        for bound in value["bounds"]:
            vector(bound, 3)
    require(safe_text(value["label"], 128) and bool(value["label"]), "Invalid display name")
    require(
        value["mobility"] in ("static", "kinetic", "portable", "articulated", "logical")
        and value["replication"] in ("manifest", "on_change", "continuous", "derived")
        and value["lifetime"] in ("world_persistent", "session_transient")
        and value["activity"] in ("inactive", "active", "sleeping"),
        "Unsupported object policy",
    )
    if value["authority"] is not None or value["group"] is not None:
        require(value["replication"] == "continuous", "Invalid object authority policy")
    capabilities(value["capabilities"])
    if "stations" in value:
        stations = value["stations"]
        require(isinstance(stations, list) and 0 < len(stations) <= 8, "Invalid station list")
        for station in stations:
            station_definition(station)
        require(len({item["id"] for item in stations}) == len(stations), "Repeated station")
    if "building" in value:
        identifier(value["building"])
        require(
            value["lifetime"] == "session_transient"
            and value["authority"] is None
            and "occupancy" not in value
            and value["activity"] == "inactive",
            "Invalid interior avatar context",
        )
    if "quarantined" in value:
        require(
            "stations" in value
            and value["quarantined"] is True
            and "occupancy" not in value
            and value["authority"] is None,
            "Invalid vehicle quarantine",
        )
    if "occupancy" in value:
        occupancy(value["occupancy"])
    require(isinstance(value["initial"], dict), "Invalid initial state")
    metadata(value["initial"])
    if value["replication"] == "continuous":
        if value["lifetime"] == "session_transient":
            state(value["state"])
        elif "stations" in value:
            vehicle_state(value["state"])
        else:
            kinematic_state(value["state"])
    else:
        require(
            isinstance(value["state"], dict) and value["state"].keys() == value["initial"].keys(),
            "Invalid object state",
        )
        metadata(value["state"])
        if "progress" in value["state"]:
            require(
                type(value["state"]["progress"]) in (int, float)
                and 0 <= value["state"]["progress"] <= 1
                and type(value["state"].get("locked")) is bool,
                "Invalid fixture state",
            )


def metadata(value, depth=0):
    require(depth < 6, "Metadata nesting limit")
    if isinstance(value, dict):
        require(len(value) <= 32, "Metadata field limit")
        for key, child in value.items():
            identifier(key)
            metadata(child, depth + 1)
    elif isinstance(value, list):
        require(len(value) <= 32, "Metadata list limit")
        for child in value:
            metadata(child, depth + 1)
    elif isinstance(value, str):
        require(
            safe_text(value, 256),
            "Invalid metadata string",
        )
    elif type(value) in (float, int):
        require(-1e8 <= value <= 1e8, "Invalid metadata number")
    else:
        require(value is None or type(value) is bool, "Unsupported metadata")


def message(kind, **values):
    return {"type": kind, "v": VERSION, **values}


CONVERSATION_BINDING = "world_instance building zone epoch grant request"
CONVERSATION_SESSION = f"{CONVERSATION_BINDING} conversation revision"

MOTION_BINDING = "world_instance object_id epoch session"
MOTION_RESPONSE = (
    f"{MOTION_BINDING} sequence tick disposition accepted_sequence accepted_tick revision"
)


SCHEMAS = {
    "hello": "compatibility",
    "welcome": "world world_instance session compatibility",
    "snapshot": "objects revision",
    "changes": "objects revision",
    "register": "asset",
    "registered": "object",
    "authority": "object_id session epoch",
    "update": "object_id state epoch activity",
    "motion_ack": MOTION_RESPONSE,
    "motion_correction": f"{MOTION_RESPONSE} correction state",
    "resume_motion": f"{MOTION_BINDING} correction",
    "state": "object_id state epoch activity revision time_ms",
    "removed": "object_id revision",
    "ping": "nonce",
    "pong": "nonce time_ms",
    "error": "code detail",
    "disconnect": "",
    "station_enter": "request world_instance object_id station_id epoch revision",
    "station_exit": "request world_instance object_id station_id epoch revision",
    "building_transition": "world_instance building epoch request entering",
    "building_result": "building request accepted code revision",
    "conversation_open": f"{CONVERSATION_BINDING} target target_epoch",
    "conversation_send": f"{CONVERSATION_SESSION} text",
    "conversation_close": CONVERSATION_SESSION,
    "conversation_turn_submit": f"{CONVERSATION_SESSION} sequence code text",
    "conversation_state": "conversation request revision status code participants",
    "conversation_event": "conversation revision sequence speaker text",
    "conversation_turn_request": "conversation epoch revision sequence participant history",
    "interior_binding": "object_id world_instance building zone frame_id epoch grant",
    "interior_input": "world_instance building zone frame_id epoch grant request "
    "control_generation first_step inputs",
    "interior_intent": "world_instance building zone frame_id epoch grant request target",
    "interior_snapshot": "building zone frame_id revision time_ms occupants",
    "vehicle_update": "world_instance object_id grant epoch avatar_id state",
    "vehicle_ack": "world_instance object_id grant epoch sequence tick revision",
    "station_result": "request object_id station_id accepted code revision",
}


def conversation_text(text):
    require(
        isinstance(text, str)
        and 0 < len(text) <= CONVERSATION_TEXT_BYTES
        and bool(text.strip())
        and all(char.isprintable() for char in text)
        and len(text.encode("utf-8")) <= CONVERSATION_TEXT_BYTES,
        "Invalid conversation text",
    )


def conversation_payload(kind, value):
    if kind in {"conversation_send", "conversation_event"}:
        conversation_text(value["text"])
    elif kind == "conversation_turn_submit":
        require(value["code"] in {"accepted", "provider_unavailable"}, "Invalid turn outcome")
        if value["code"] == "accepted":
            conversation_text(value["text"])
        else:
            require(value["text"] == "", "Unexpected failure text")
    elif kind == "conversation_state":
        require(
            value["status"] in {"pending", "active", "thinking", "closed"}, "Invalid session status"
        )
        participants = value["participants"]
        require(isinstance(participants, list) and len(participants) <= 2, "Invalid roster")
        for person in participants:
            fields(person, "id name")
            identifier(person["id"])
            require(safe_text(person["name"], 80), "Invalid name")
        require(
            len({person["id"] for person in participants}) == len(participants),
            "Duplicate identity",
        )
    elif kind == "conversation_turn_request":
        require(uuid_v4(value["participant"]), "Invalid conversation participant")
        history = value["history"]
        require(
            isinstance(history, list) and 1 <= len(history) <= CONVERSATION_HISTORY,
            "Invalid conversation history",
        )
        for turn in history:
            fields(turn, "role text")
            require(turn["role"] in {"visitor", "responder"}, "Invalid dialogue role")
            conversation_text(turn["text"])
        require(history[-1]["role"] == "visitor", "Invalid pending turn")


def validate(value):
    require(isinstance(value, dict), "Expected a message object")
    version = value.get("v")
    if type(version) is not int or version != VERSION:
        raise ProtocolError(f"Expected protocol version {VERSION}", "version_mismatch")
    kind = value.get("type")
    require(isinstance(kind, str) and kind in SCHEMAS, "Unknown message type")
    removed_fields = " removed" if kind == "changes" and "removed" in value else ""
    fields(value, f"type v {SCHEMAS[kind]}{removed_fields}")
    for key in (
        "world",
        "world_instance",
        "session",
        "asset",
        "object_id",
        "group",
        "code",
        "correction",
        "station_id",
        "grant",
        "avatar_id",
        "building",
        "zone",
        "frame_id",
        "target",
        "conversation",
        "speaker",
    ):
        if key in value:
            identifier(value[key])
    for key in (
        "revision",
        "epoch",
        "time_ms",
        "sequence",
        "tick",
        "accepted_sequence",
        "accepted_tick",
        "request",
        "target_epoch",
        "control_generation",
        "first_step",
    ):
        if key in value:
            counter(value[key])
    if kind in {"hello", "welcome"}:
        compatibility(value["compatibility"])
    if kind in {"snapshot", "changes"}:
        rows = value["objects"]
        require(isinstance(rows, list) and len(rows) <= 128, "Invalid snapshot")
        for row in rows:
            object_record(row)
        require(len({row["id"] for row in rows}) == len(rows), "Repeated snapshot ID")
        if "removed" in value:
            removed = value["removed"]
            require(isinstance(removed, list) and 0 < len(removed) <= 128, "Invalid removal batch")
            for identity in removed:
                identifier(identity)
            require(
                len(set(removed)) == len(removed)
                and not set(removed) & {row["id"] for row in rows},
                "Conflicting change batch",
            )
    elif kind == "registered":
        object_record(value["object"])
    elif kind in {"update", "state"}:
        state(value["state"])
        require(value["activity"] in ("active", "sleeping"), "Invalid motion activity")
    elif kind == "vehicle_update":
        vehicle_state(value["state"])
    elif kind == "motion_ack":
        require(
            value["disposition"] == "accepted"
            and value["sequence"] == value["accepted_sequence"]
            and value["tick"] == value["accepted_tick"],
            "Inconsistent motion acknowledgment",
        )
    elif kind == "motion_correction":
        state(value["state"])
        require(
            value["disposition"] == "rejected"
            and value["accepted_sequence"] < value["sequence"]
            and value["accepted_sequence"] == value["state"]["sequence"]
            and value["accepted_tick"] == value["state"]["tick"],
            "Inconsistent motion correction",
        )
    elif kind in {"ping", "pong"}:
        counter(value["nonce"])
    elif kind == "building_transition":
        require(type(value["entering"]) is bool, "Invalid transition direction")
    elif kind in {"station_result", "building_result"}:
        require(type(value["accepted"]) is bool, "Invalid station outcome")
        require(value["accepted"] == (value["code"] == "accepted"), "Inconsistent station outcome")
    elif kind in CONVERSATION_CLIENT | CONVERSATION_SERVER:
        conversation_payload(kind, value)
    elif kind == "interior_input":
        controls = value["inputs"]
        require(
            type(controls) is list
            and 0 < len(controls) <= MAX_INPUT_STEPS
            and value["first_step"] > 0,
            "Invalid indoor control window",
        )
        for axes in controls:
            vector(axes, 3)
            require(all(abs(axis) <= 1 for axis in axes), "Invalid indoor controls")
    elif kind == "interior_snapshot":
        rows = value["occupants"]
        require(isinstance(rows, list) and len(rows) <= 32, "Invalid indoor roster")
        for row in rows:
            fields(
                row,
                "id asset position yaw epoch revision sequence moving "
                "activity target task outcome available tick linear_velocity angular_velocity "
                "held control_generation applied_step applied_tick",
            )
            for key in ("id", "asset", "target", "outcome"):
                identifier(row[key])
            for key in (
                "epoch",
                "revision",
                "sequence",
                "task",
                "tick",
                "control_generation",
                "applied_step",
                "applied_tick",
            ):
                counter(row[key])
            require(row["revision"] <= value["revision"], "Invalid indoor revision")
            for axis in ("position", "linear_velocity", "angular_velocity"):
                vector(row[axis], 3)
            vector([row["yaw"]], 1)
            require(abs(row["yaw"]) <= math.pi, "Invalid indoor yaw")
            require(
                type(row["moving"]) is bool
                and type(row["held"]) is bool
                and row["applied_tick"] <= row["tick"]
                and row["applied_step"] <= row["applied_tick"]
                and bool(row["applied_step"]) == bool(row["applied_tick"]),
                "Invalid indoor motion acknowledgment",
            )
            require(
                row["activity"]
                in (
                    "idle",
                    "planning",
                    "moving",
                    "arrived",
                    "waiting",
                    "failed",
                    "stopped",
                    "reassessing",
                    "conversing",
                ),
                "Invalid indoor activity",
            )
            destinations = row["available"]
            require(
                isinstance(destinations, list) and len(destinations) <= 16, "Invalid destinations"
            )
            for target in destinations:
                identifier(target)
            require(len(set(destinations)) == len(destinations), "Duplicate destinations")
        require(len({row["id"] for row in rows}) == len(rows), "Repeated interior entity")
    elif kind == "error":
        require(safe_text(value["detail"], 256), "Invalid error")
    return value


def encode(value):
    validate(value)
    payload = json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")
    require(0 < len(payload) <= MAX_PAYLOAD, "Invalid frame length")
    return HEADER.pack(len(payload)) + payload


def unique_pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Repeated JSON key")
    return result


def invalid_constant(_):
    raise ProtocolError("Non-finite JSON number")


def bounded_number(token, convert):
    require(len(token) <= MAX_NUMBER, "JSON number token limit")
    value = convert(token)
    require(math.isfinite(value), "Non-finite JSON number")
    return value


def check_depth(payload):
    depth = 0
    quoted = False
    escaped_index = -1
    for count, match in enumerate(STRUCTURAL.finditer(payload), 1):
        require(count <= MAX_STRUCTURAL, "JSON structural token limit")
        position = match.start()
        if position == escaped_index:
            continue
        character = payload[position]
        if character == 34:
            quoted = not quoted
        elif quoted:
            if character == 92:
                escaped_index = position + 1
        elif character in (91, 123):
            depth += 1
            require(depth <= MAX_DEPTH, "JSON nesting limit")
        elif character in (93, 125):
            depth -= 1
            require(depth >= 0, "Invalid JSON nesting")


async def read_frame(reader, *, charge=None, maximum=MAX_PAYLOAD):
    (size,) = HEADER.unpack(await reader.readexactly(HEADER.size))
    require(0 < size <= maximum, "Invalid frame length")
    if charge is not None:
        charge(size + HEADER.size)
    payload = await reader.readexactly(size)
    check_depth(payload)
    try:
        value = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=unique_pairs,
            parse_constant=invalid_constant,
            parse_int=lambda token: bounded_number(token, int),
            parse_float=lambda token: bounded_number(token, float),
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ProtocolError("Invalid JSON payload") from error
    return validate(value), size + HEADER.size
