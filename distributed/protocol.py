"""Versioned messages and bounded length-prefixed JSON frames."""

import json
import math
import struct

VERSION = 2
MAX_PAYLOAD = 64 * 1024
HEADER = struct.Struct("!I")
CLIPS = {"Idle", "Walk", "Run", "Turn"}
CLIENT_TYPES = {"hello", "register", "update", "ping", "disconnect"}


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
    if value["bounds"] is not None:
        require(isinstance(value["bounds"], list) and len(value["bounds"]) == 2, "Invalid bounds")
        for bound in value["bounds"]:
            vector(bound, 3)
    require(isinstance(value["label"], str), "Invalid display name")
    require(isinstance(value["capabilities"], list), "Invalid capabilities")
    for capability in value["capabilities"]:
        identifier(capability)
    require(isinstance(value["initial"], dict), "Invalid initial state")
    if value["replication"] == "continuous":
        state(value["state"])
    else:
        require(isinstance(value["state"], dict), "Invalid object state")


def message(kind, **values):
    return {"type": kind, "v": VERSION, **values}


SCHEMAS = {
    "hello": "compatibility",
    "welcome": "world world_instance session compatibility",
    "snapshot": "objects revision",
    "changes": "objects revision",
    "register": "asset",
    "registered": "object",
    "authority": "object_id session epoch",
    "update": "object_id state epoch activity",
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
    for key in ("world", "world_instance", "session", "asset", "object_id", "group", "code"):
        if key in value:
            identifier(value[key])
    for key in ("revision", "epoch", "time_ms"):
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
    elif kind in {"ping", "pong"}:
        counter(value["nonce"])
    elif kind == "error":
        require(isinstance(value["detail"], str) and len(value["detail"]) <= 256, "Invalid error")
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


async def read_frame(reader):
    (size,) = HEADER.unpack(await reader.readexactly(HEADER.size))
    require(0 < size <= MAX_PAYLOAD, "Invalid frame length")
    payload = await reader.readexactly(size)
    try:
        value = json.loads(
            payload.decode("utf-8"), object_pairs_hook=unique_pairs, parse_constant=invalid_constant
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ProtocolError("Invalid JSON payload") from error
    return validate(value), size + HEADER.size
