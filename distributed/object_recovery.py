"""Capability-scoped L1 records for approved, independently parked world objects."""

import math
from dataclasses import replace

from .catalog import fingerprint
from .collision import InvalidCollision
from .protocol import ProtocolError, fields, vehicle_state
from .stations import chassis_bounds, parked, station_for

POLICIES = {"hangar-jeep": "parked_ground_vehicle"}
SCHEMA_VERSION = 1


def scope(world, vehicle):
    return fingerprint([world.compatibility["layout_sha256"], vehicle.definition])


def placement_clear(registry, vehicle, station):
    collision = registry.collision
    chassis = chassis_bounds(vehicle.state, station["running_gear"])
    low, high = chassis.world
    if not all(collision.contains(point) for point in (low, high)):
        return False
    # Separate the yaw-oriented chassis from each authored AABB in X/Z and Y.
    (a, bottom, c), (b, top, d) = chassis.local
    for lower, upper in collision.candidates(
        low, high, registry.collision_state, include_vehicle=False
    ):
        if upper[1] <= bottom or lower[1] >= top:
            continue
        corners = [
            chassis.point((x, 0, z)) for x in (lower[0], upper[0]) for z in (lower[2], upper[2])
        ]
        x, _, z = zip(*corners)
        if (
            min(x) < b
            and max(x) > a
            and min(z) < d
            and max(z) > c
            and all(lower[i] < high[i] and upper[i] > low[i] for i in (0, 2))
        ):
            return False
    return all(not collision.swept(point, point, [chassis]) for point in registry.spawns)


def settled_record(registry, vehicle):
    if (
        vehicle.identity not in POLICIES
        or vehicle.occupancy is not None
        or vehicle.authority is not None
        or vehicle.group is not None
    ):
        return None
    station = station_for(vehicle, "driver")
    try:
        if not parked(registry, vehicle, station) or not placement_clear(
            registry, vehicle, station
        ):
            return None
    except InvalidCollision:
        return None
    return {
        "position": vehicle.state["position"].copy(),
        "orientation": vehicle.state["orientation"].copy(),
        "wheel_heights": vehicle.state["wheel_heights"].copy(),
        "steering": vehicle.state["steering"],
    }


def restore(registry, vehicle, record):
    fields(record, "position orientation wheel_heights steering")
    state = vehicle.state | record
    vehicle_state(state)
    # Canonicalize quaternion length, which has a small wire tolerance.
    q = state["orientation"]
    length = math.hypot(*q)
    state["orientation"] = [component / length for component in q]
    candidate = replace(vehicle, state=state)
    if settled_record(registry, candidate) is None:
        raise ProtocolError("Parked placement is unsupported or obstructed")
    registry.objects[vehicle.identity] = candidate
    return candidate
