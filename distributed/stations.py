"""Bounded station predicates over accepted vehicle state and the Arrival collision projection."""

import math

from game.pilot_limits import PILOT_EYE_HEIGHT, PILOT_HEIGHT, PILOT_RADIUS, STEP_HEIGHT, WALKABLE_Y

from .collision import InvalidCollision, VehicleBounds
from .protocol import ProtocolError


def multiply(left, right):
    x, y, z, w = left
    a, b, c, d = right
    return [
        w * a + x * d + y * c - z * b,
        w * b - x * c + y * d + z * a,
        w * c + x * b - y * a + z * d,
        w * d - x * a - y * b - z * c,
    ]


def transform(pose, local):
    q = pose["orientation"]
    rotated = multiply(multiply(q, [*local, 0]), [-q[0], -q[1], -q[2], q[3]])
    length_squared = sum(component**2 for component in q)
    return [base + offset / length_squared for base, offset in zip(pose["position"], rotated)]


def station_for(vehicle, station_id):
    for definition in vehicle.definition.get("stations", ()):
        if definition["id"] == station_id:
            if (
                definition["authorization"] == "character_lease"
                and definition["policy"] == "exclusive"
                and definition["capabilities"] == ["drive"]
                and "drive" in vehicle.definition["capabilities"]
            ):
                return definition
            break
    raise ProtocolError("Unsupported operating station", "unknown_station")


def chassis_bounds(state, gear):
    corners = [
        transform(state, (x, y, z))
        for x in (gear["chassis_low"][0], gear["chassis_high"][0])
        for y in (gear["chassis_low"][1], gear["chassis_high"][1])
        for z in (gear["chassis_low"][2], gear["chassis_high"][2])
    ]
    world = tuple(zip(*((min(axis), max(axis)) for axis in zip(*corners))))
    origin = state["position"]
    heading = transform(state, (0, 0, 1))
    x, z = heading[0] - origin[0], heading[2] - origin[2]
    length = math.hypot(x, z)
    bounds = VehicleBounds(
        world, (), tuple(origin[::2]), (z / length, -x / length), (x / length, z / length)
    )
    local = tuple(
        zip(*((min(axis), max(axis)) for axis in zip(*(bounds.point(p) for p in corners))))
    )
    return VehicleBounds(world, local, bounds.center, bounds.side, bounds.forward)


def parked(registry, vehicle, station):
    state = vehicle.state
    gear = station["running_gear"]
    horizontal = math.hypot(*state["linear_velocity"][::2])
    up = transform(state, (0, 1, 0))[1] - state["position"][1]
    if (
        station["eligibility"] != "supported_parked"
        or vehicle.quarantined
        or not state["supported"]
        or not state["parking_brake"]
        or horizontal > gear["exit_speed"]
        or abs(state["linear_velocity"][1]) > 0.4
        or math.hypot(*state["angular_velocity"]) > gear["exit_speed"]
        or up < math.cos(math.radians(32))
    ):
        return False
    # Check the reported suspension against headless terrain. Allow 12 cm for
    # projected terrain and the authored rest wheel offsets.
    supports = 0
    for (x, z), radius, height in zip(gear["axles"], gear["radii"], state["wheel_heights"]):
        point = transform(state, (x, 0, z))
        if registry.collision.contains(point):
            ground = registry.collision.height(point[0], point[2])
            supports += abs(state["position"][1] + height - radius - ground) <= 0.12
    return supports >= 3


def exit_positions(registry, vehicle, station, avatar):
    collision = registry.collision
    for name, anchor in station["exits"].items():
        point = transform(vehicle.state, anchor)
        if not collision.contains(point):
            continue
        floor = collision.floor(point)
        slope = collision.gradient(point)
        if (
            abs(point[1] - floor) > STEP_HEIGHT
            or 1 / math.sqrt(1 + math.hypot(*slope) ** 2) < WALKABLE_Y
        ):
            continue
        point[1] = floor
        entry = station["entries"].get(name.replace("Exit.", "Entry.", 1))
        if entry is None:
            continue
        door = transform(vehicle.state, entry)
        if not collision.contains(door):
            continue
        door_floor = collision.floor(door)
        door[1] = door_floor
        if abs(door_floor - floor) > STEP_HEIGHT or not collision.path_clear(
            [door, point], registry.collision_state, include_vehicle=False
        ):
            continue
        if not registry.safe_location_point(point):
            continue
        if any(
            other.identity != avatar.identity
            and other.occupancy is None
            and abs(other.state["position"][1] - point[1]) < PILOT_HEIGHT
            and math.dist(other.state["position"][::2], point[::2]) < 2 * PILOT_RADIUS
            for other in (registry.objects[identity] for identity in registry.avatars.values())
        ):
            continue
        yield point


def reachable(registry, vehicle, station, avatar):
    feet = avatar.state["position"]
    eye = [feet[0], feet[1] + PILOT_EYE_HEIGHT, feet[2]]
    if not avatar.supported or not registry.safe_location_point(feet):
        return False
    if (
        min(math.dist(eye, transform(vehicle.state, p)) for p in station["entries"].values())
        > station["reach"]
    ):
        return False
    try:
        return any(
            math.dist(feet, point) <= station["reach"]
            and registry.collision.path_clear([feet, point], registry.collision_state)
            for point in exit_positions(registry, vehicle, station, avatar)
        )
    except InvalidCollision:
        return False
