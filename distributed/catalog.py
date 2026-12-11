"""Build the lightweight Arrival catalog from authored JSON and a client-side export."""

import hashlib
import json
import math
from dataclasses import asdict
from enum import Enum
from pathlib import Path

from game.building_definitions import BUILDINGS
from game.building_package import package_for
from game.pedestrian import VERSION as PEDESTRIAN_VERSION
from game.spatial import arrival_frames

from .interior import load_configuration
from .protocol import VERSION, ProtocolError, station_definition

ROOT = Path(__file__).resolve().parents[1]
ARRIVAL = ROOT / "assets/worlds/arrival"
PROJECTION = Path(__file__).with_name("arrival_projection.json")
COLLISION = Path(__file__).with_name("arrival_collision.json")
PILOT_ASSET = "female_pilot"
RUNTIME_CONTRACT = 7
MAX_SESSIONS = 16


class Mobility(str, Enum):
    STATIC = "static"
    KINETIC = "kinetic"
    PORTABLE = "portable"
    ARTICULATED = "articulated"
    LOGICAL = "logical"


class Replication(str, Enum):
    MANIFEST = "manifest"
    ON_CHANGE = "on_change"
    CONTINUOUS = "continuous"
    DERIVED = "derived"


class Activity(str, Enum):
    INACTIVE = "inactive"
    SLEEPING = "sleeping"
    ACTIVE = "active"


class Lifetime(str, Enum):
    WORLD = "world_persistent"
    SESSION = "session_transient"


def spawn_position(trolley_position, slot):
    x, y, z = trolley_position
    return [x + 13 + 4 * (slot // 2), y, z - 3 + 5 * (slot % 2)]


def load_spawns():
    rows = read(PROJECTION)["pilot_spawns"]
    if len(rows) != MAX_SESSIONS:
        raise ValueError("Arrival pilot spawn projection is incomplete")
    return rows


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_collision(projection=None, path=COLLISION, *, include_buildings=True):
    from .collision import VERSION as collision_version

    projection = read(PROJECTION) if projection is None else projection
    if path.stat().st_size > 2 * 1024**2:
        raise ValueError("Arrival collision export exceeds the size budget")
    data = read(path)
    if data.get("version") != collision_version or fingerprint(data) != projection.get(
        "headless_collision_sha256"
    ):
        raise ValueError("Incompatible Arrival world collision export")
    if include_buildings and (configured := package_for()) is not None:
        package, _ = configured
        data["proxies"].extend(package["collision"])
    return data


def manifests(directory=ARRIVAL):
    return {
        name: read(directory / f"{name}.json")
        for name in ("world", "objects", "recovery", "item_products")
    }


def critical(value):
    """Drop logical file locations, display-only fields, and developer render/cache tuning."""
    ignored = {
        "path",
        "directory",
        "registry_directory",
        "visual",
        "color",
        "description",
        "name",
        "label",
        "prefetch_seconds",
        "cpu_cache_size",
        "cpu_cache_bytes",
        "view_distance",
        "budget",
        "max_level",
        "cells",
        "cache_size",
        "hysteresis",
        "camera_obstruction",
    }
    if isinstance(value, dict):
        return {key: critical(item) for key, item in value.items() if key not in ignored}
    if isinstance(value, list):
        return [critical(item) for item in value]
    return value


def yaw_quaternion(degrees):
    angle = math.radians(degrees) / 2
    return [0, math.sin(angle), 0, math.cos(angle)]


def definition(
    identity,
    asset,
    label,
    position,
    *,
    orientation=None,
    bounds=None,
    parent=None,
    mobility=Mobility.STATIC,
    replication=Replication.MANIFEST,
    capabilities=(),
    initial=None,
):
    return {
        "id": identity,
        "asset": asset,
        "label": label,
        "position": position,
        "orientation": orientation or [0, 0, 0, 1],
        "bounds": bounds,
        "parent": parent,
        "mobility": mobility.value,
        "replication": replication.value,
        "lifetime": Lifetime.WORLD.value,
        "capabilities": list(capabilities),
        "initial": initial or {},
    }


def catalog_rows(documents, projection):
    world, recovery = documents["world"], documents["recovery"]
    rows = {}
    for entity in world["entities"]:
        identity, asset = entity["id"], entity["asset"]
        kind = world["assets"][asset]["type"]
        kinetic = kind in {"aircraft", "ground_vehicle"}
        resolved = projection["poses"][identity]
        rows[identity] = definition(
            identity,
            asset,
            identity,
            resolved["position"],
            orientation=resolved["orientation"],
            bounds=resolved.get("bounds"),
            parent=entity.get("parent"),
            mobility=(
                Mobility.KINETIC
                if kinetic
                else Mobility.LOGICAL
                if kind == "character"
                else Mobility.STATIC
            ),
            replication=Replication.CONTINUOUS if kinetic else Replication.MANIFEST,
            capabilities=["spawn_template"] if kind == "character" else [],
            initial=entity.get("initial_state"),
        )
    recovery_objects = documents["objects"]["objects"] | recovery["objects"]
    sdk = recovery["sdk_vehicles"]["trolley"]
    product_ids = {product["part_number"] for product in documents["item_products"]}
    replaced = set(sdk["replaces"])
    for identity, spec in recovery_objects.items():
        if identity in replaced:
            continue
        kind = spec["type"]
        resolved = projection["poses"][identity]
        parent = spec.get("container")
        mobility, policy = Mobility.STATIC, Replication.MANIFEST
        flags = []
        initial = {}
        if identity == "trolley":
            kind, mobility, policy = "ATAT_773", Mobility.KINETIC, Replication.CONTINUOUS
        elif identity == "crane_station":
            flags.append("inspect")
        elif kind in {"door", "gate", "drawer", "panel"}:
            policy = Replication.ON_CHANGE
            flags.append("inspect")
            initial = {"progress": 0, "locked": bool(spec.get("key"))}
        elif identity in recovery["cargo"]["batteries"]:
            initial = recovery["cargo"]["batteries"][identity].copy()
            kind = initial["interface"]
            mobility, policy = Mobility.PORTABLE, Replication.DERIVED
            parent = "trolley" if initial["slot"] == "installed" else "battery_station"
        elif identity in recovery["credential_products"]:
            kind = recovery["credential_products"][identity]
            mobility = Mobility.PORTABLE
            policy = Replication.DERIVED if parent else Replication.ON_CHANGE
        elif identity == "trolley_battery_bay":
            parent, policy = "trolley", Replication.DERIVED
        if mobility is Mobility.PORTABLE and kind not in product_ids:
            raise ValueError(f"Unknown catalog product {kind!r}")
        rows[identity] = definition(
            identity,
            kind,
            spec.get("name", identity),
            resolved["position"],
            orientation=resolved.get("orientation"),
            bounds=resolved.get("bounds"),
            parent=parent,
            mobility=mobility,
            replication=policy,
            capabilities=flags,
            initial=initial,
        )
    if any(row["parent"] and row["parent"] not in rows for row in rows.values()):
        raise ValueError("Catalog parent missing")
    if len(rows) != len(world["entities"]) + len(recovery_objects) - len(replaced):
        raise ValueError("Duplicate catalog identity")
    return rows


def load_catalog(directory=ARRIVAL, projection_path=PROJECTION, collision_path=COLLISION):
    documents = manifests(directory)
    projection = read(projection_path)
    layout = fingerprint(critical(documents))
    if projection["source_sha256"] != layout:
        raise ValueError("Arrival projection is stale. Run tools.export_network_catalog")
    load_collision(projection, collision_path)
    rows = catalog_rows(documents, projection)
    world = documents["world"]
    for identity, stations in projection["stations"].items():
        if identity not in rows or rows[identity]["mobility"] != Mobility.KINETIC:
            raise ValueError("Station definition requires an authored kinetic object")
        for station in stations:
            station_definition(station)
        rows[identity]["stations"] = stations
        rows[identity]["capabilities"] = sorted(
            {capability for station in stations for capability in station["capabilities"]}
        )
    for identity, building in BUILDINGS.items():
        if identity in rows:
            raise ValueError("Duplicate building identity")
        rows[identity] = definition(
            identity,
            Path(building.exterior).stem,
            building.name,
            list(building.position),
            orientation=yaw_quaternion(building.yaw),
            capabilities=["building_portal"],
        )
    room_configuration = load_configuration()
    configured = package_for()
    descriptor = {
        "definition": world["world_id"],
        "definition_revision": world["schema_version"],
        "layout_sha256": fingerprint(
            [
                layout,
                critical(projection["poses"]),
                projection["collision_sha256"],
                projection["headless_collision_sha256"],
                projection["pilot_spawns"],
            ]
        ),
        "coordinates": world["coordinates"] | {"orientation": "XYZW"},
        "asset_contract": RUNTIME_CONTRACT,
        "catalog_revision": fingerprint(
            [
                critical(rows),
                [asdict(b) for b in BUILDINGS.values()],
                room_configuration,
                PEDESTRIAN_VERSION,
                arrival_frames(BUILDINGS, room_configuration[0], rows).descriptor(),
            ]
            + ([configured[0]] if configured else [])
        ),
        "protocol": VERSION,
        "simulation": {"pilot_revision": 1, "tick_hz": 120, "profile": "arrival-q12c"},
    }
    return descriptor, rows


def pedestrian_recovery_contract(compatibility, objects):
    """Grounded pilot checkpoints retain the pre-station compatibility scope."""
    definitions = {}
    for identity, obj in objects.items():
        if (
            obj.definition["lifetime"] == Lifetime.WORLD
            and "building_portal" not in obj.definition["capabilities"]
        ):
            definition = obj.definition.copy()
            if definition.pop("stations", None) is not None:
                definition["capabilities"] = []
            definitions[identity] = definition
    return compatibility | {
        "protocol": 3,
        "asset_contract": 1,
        "catalog_revision": fingerprint(critical(definitions)),
    }


def check_compatible(expected, actual):
    for key in tuple(expected) + tuple(sorted(set(actual) - set(expected))):
        if actual.get(key) != expected.get(key):
            raise ProtocolError(f"Incompatible world descriptor field: {key}", "world_mismatch")
