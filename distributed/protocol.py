"""Versioned messages and bounded length-prefixed JSON frames."""

import json
import math
import re
import struct

VERSION = 3
MAX_PAYLOAD = 64 * 1024
MAX_DEPTH = 16
MAX_NUMBER = 32
MAX_STRUCTURAL = 32768
STRUCTURAL = re.compile(rb'["\\{}\[\],:]')
HEADER = struct.Struct("!I")
CLIPS = {"Idle", "Walk", "Run", "Turn"}
CLIENT_TYPES = {"hello", "register", "update", "resume_motion", "ping", "disconnect"}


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


def state(value):
    fields(value, "sequence tick position orientation linear_velocity angular_velocity clip")
    counter(value["sequence"])
    counter(value["tick"])
    for key in ("position", "linear_velocity", "angular_velocity"):
        vector(value[key], 3)
    quat = value["orientation"]
    vector(quat, 4)
    require(abs(math.hypot(*quat) - 1) < 0.002, "Expected a unit XYZW quaternion")
    require(isinstance(value["clip"], str) and value["clip"] in CLIPS, "Unknown pilot clip")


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
    fields(
        value,
        "id asset label position orientation bounds parent mobility replication "
        "lifetime capabilities initial authority group state revision epoch activity "
        "time_ms owner container",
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
    require(
        isinstance(value["capabilities"], list) and len(value["capabilities"]) <= 16,
        "Invalid capabilities",
    )
    for capability in value["capabilities"]:
        identifier(capability)
    require(isinstance(value["initial"], dict), "Invalid initial state")
    metadata(value["initial"])
    if value["replication"] == "continuous":
        state(value["state"])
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
}


def validate(value):
    require(isinstance(value, dict), "Expected a message object")
    version = value.get("v")
    if type(version) is not int or version != VERSION:
        raise ProtocolError(f"Expected protocol version {VERSION}", "version_mismatch")
    kind = value.get("type")
    require(isinstance(kind, str) and kind in SCHEMAS, "Unknown message type")
    fields(value, f"type v {SCHEMAS[kind]}")
    for key in (
        "world",
        "world_instance",
        "session",
        "asset",
        "object_id",
        "group",
        "code",
        "correction",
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
    elif kind == "registered":
        object_record(value["object"])
    elif kind in {"update", "state"}:
        state(value["state"])
        require(value["activity"] in ("active", "sleeping"), "Invalid motion activity")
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
