"""Headless Arrival terrain, static proxies and swept pedestrian acceptance."""

import math
from collections import defaultdict
from dataclasses import dataclass

from game.contact_queries import segment_box_distance_squared
from game.pilot_limits import (
    PILOT_FALL_SPEED,
    PILOT_GRAVITY,
    PILOT_HEIGHT,
    PILOT_JUMP_SPEED,
    PILOT_RADIUS,
    PILOT_RUN_SPEED,
    PILOT_TICK_HZ,
    STEP_HEIGHT,
    WALKABLE_Y,
)

from .validation import InvalidMotion

VERSION = 1
ARRIVAL_BOUNDS = (-512, 1024, 3840, 5632)
CELL_SIZE = 128
MAX_CANDIDATES = 96
MAX_QUERY_CELLS = 9
MAX_SWEEP_SAMPLES = 72
RADIUS, HEIGHT = PILOT_RADIUS, PILOT_HEIGHT
GROUND_EPSILON = 0.002
CONTACT_RADIUS_SQUARED = (RADIUS - 1e-5) ** 2
# A near-zero vertical speed can occur near the apex for less than one publication.
AIR_QUIET_TICKS = math.ceil(PILOT_TICK_HZ * (0.1 + 0.2 / PILOT_GRAVITY))
TERRAIN_OFFSETS = ((0, 0), (RADIUS, 0), (-RADIUS, 0), (0, RADIUS), (0, -RADIUS))


class InvalidCollision(InvalidMotion):
    def __init__(self, detail):
        super().__init__(detail)
        self.code = "invalid_collision"


def components(row, count):
    if len(row) != count or any(
        type(v) not in (float, int) or not math.isfinite(v) or abs(v) > 100000 for v in row
    ):
        raise ValueError("Invalid collision vector")
    return tuple(row)


@dataclass(frozen=True)
class Proxy:
    identity: str
    lower: tuple
    upper: tuple
    travel: tuple
    moving: bool

    def bounds(self, state):
        if not self.moving or state["locked"]:
            return self.lower, self.upper
        delta = [axis * state["progress"] for axis in self.travel]
        return (
            tuple(a + d for a, d in zip(self.lower, delta)),
            tuple(a + d for a, d in zip(self.upper, delta)),
        )

    def partition_bounds(self):
        return (
            tuple(a + min(0, d) for a, d in zip(self.lower, self.travel)),
            tuple(a + max(0, d) for a, d in zip(self.upper, self.travel)),
        )


@dataclass(frozen=True)
class VehicleBounds:
    """Yaw-aligned chassis envelope with vertical pitch and roll extents."""

    world: tuple
    local: tuple
    center: tuple
    side: tuple
    forward: tuple

    def point(self, position):
        x, y, z = position
        x -= self.center[0]
        z -= self.center[1]
        return (x * self.side[0] + z * self.side[1], y, x * self.forward[0] + z * self.forward[1])


class CollisionWorld:
    def __init__(self, data):
        required = {
            "version",
            "bounds",
            "grid",
            "heights",
            "floors",
            "footprints",
            "grading",
            "proxies",
        }
        if not isinstance(data, dict) or data.keys() != required or data["version"] != VERSION:
            raise ValueError("Unsupported Arrival collision-data version")
        self.dynamic_vehicle_bounds = None
        self.bounds = components(data["bounds"], 4)
        self.grid = grid = data["grid"]
        xmin, xmax, zmin, zmax = self.bounds
        if (
            type(grid) is not int
            or not 1 <= grid <= 128
            or xmin >= xmax
            or zmin >= zmax
            or any(v % grid for v in self.bounds)
            or max(xmax - xmin, zmax - zmin) > 8192
        ):
            raise ValueError("Invalid Arrival terrain lattice")
        width, depth = int((xmax - xmin) / grid) + 1, int((zmax - zmin) / grid) + 1
        if width * depth > 65536 or len(data["heights"]) != depth:
            raise ValueError("Invalid Arrival terrain dimensions")
        self.heights = tuple(components(row, width) for row in data["heights"])
        self.flat_floors = self.rectangles(data["floors"])
        self.footprints = self.rectangles(data["footprints"])
        self.clearance, self.smoothing = components(data["grading"], 2)
        if min(self.clearance, self.smoothing) < 0 or not self.footprints:
            raise ValueError("Invalid terrain grading")
        self.cells = defaultdict(list)
        self.proxies = {}
        if not data["proxies"] or len(data["proxies"]) > 4096:
            raise ValueError("Invalid Arrival collision proxy count")
        for identity, lo, hi, travel, moving in data["proxies"]:
            lo, hi, travel = components(lo, 3), components(hi, 3), components(travel, 3)
            if (
                not isinstance(identity, str)
                or not identity
                or identity in self.proxies
                or any(a >= b for a, b in zip(lo, hi))
                or type(moving) is not bool
                or (not moving and any(travel))
            ):
                raise ValueError("Invalid Arrival collision proxy")
            proxy = Proxy(identity, lo, hi, travel, moving)
            self.proxies[identity] = proxy
            lo, hi = proxy.partition_bounds()
            for tile in self.partitions(lo, hi, maximum=1024):
                self.cells[tile].append(proxy)

    @staticmethod
    def rectangles(rows):
        if len(rows) > 64:
            raise ValueError("Too many terrain mask rectangles")
        result = tuple(components(row, 4) for row in rows)
        if any(a >= b or c >= d for a, b, c, d in result):
            raise ValueError("Invalid terrain mask rectangle")
        return result

    @staticmethod
    def partitions(lo, hi, maximum):
        x, z = math.floor(lo[0] / CELL_SIZE), math.floor(lo[2] / CELL_SIZE)
        east, south = math.floor(hi[0] / CELL_SIZE), math.floor(hi[2] / CELL_SIZE)
        if (east - x + 1) * (south - z + 1) > maximum:
            raise InvalidCollision("Collision partition budget exceeded")
        return ((i, j) for i in range(x, east + 1) for j in range(z, south + 1))

    def contains(self, position):
        x, _, z = position
        a, b, c, d = self.bounds
        # One-metre normal probes and the capsule offsets must also stay in coverage.
        inset = 1.0 + RADIUS
        return a + inset <= x <= b - inset and c + inset <= z <= d - inset

    def height(self, x, z):
        a, b, c, d = self.bounds
        if not (a <= x < b and c <= z < d):
            raise InvalidCollision("Terrain query outside the authored Arrival patch")
        if any(w <= x <= e and n <= z <= s for w, e, n, s in self.flat_floors):
            return 0.0
        distance = math.inf
        for w, e, n, s in self.footprints:
            candidate = math.hypot(max(w - x, 0, x - e), max(n - z, 0, z - s))
            if candidate <= self.clearance:
                return 0.0
            if self.smoothing:
                join = max(0.0, self.smoothing - abs(distance - candidate)) / self.smoothing
                distance = min(distance, candidate) - join * join * self.smoothing / 4
            else:
                distance = min(distance, candidate)
        if distance <= self.clearance:
            return 0.0
        u, v = (x - a) / self.grid, (z - c) / self.grid
        i, j = int(u), int(v)
        u, v = u - i, v - j
        north, south = self.heights[j], self.heights[j + 1]
        return (1 - v) * ((1 - u) * north[i] + u * north[i + 1]) + v * (
            (1 - u) * south[i] + u * south[i + 1]
        )

    def gradient(self, point):
        x, _, z = point
        return (
            (self.height(x + 1, z) - self.height(x - 1, z)) / 2,
            (self.height(x, z + 1) - self.height(x, z - 1)) / 2,
        )

    def floor(self, point):
        x, _, z = point
        center = self.height(x, z)
        return max(
            center, *(self.height(x + dx, z + dz) - RADIUS for dx, dz in TERRAIN_OFFSETS[1:])
        )

    def candidates(self, start, end, state_of, *, include_vehicle=True):
        lo = [min(a, b) - RADIUS for a, b in zip(start, end)]
        hi = [max(a, b) + extra for a, b, extra in zip(start, end, (RADIUS, HEIGHT, RADIUS))]
        seen = set()
        result = []
        dynamic = self.dynamic_vehicle_bounds
        if dynamic is not None and include_vehicle:
            vehicle = dynamic()
            lower, upper = vehicle.world
            if all(a <= d and b >= c for a, b, c, d in zip(lower, upper, lo, hi)):
                result.append(vehicle)
        for tile in self.partitions(lo, hi, MAX_QUERY_CELLS):
            for proxy in self.cells.get(tile, ()):
                if proxy.identity in seen or (
                    dynamic is not None and proxy.identity == "parked:hangar-jeep"
                ):
                    continue
                if len(seen) >= MAX_CANDIDATES:
                    raise InvalidCollision("Collision candidate budget exceeded")
                seen.add(proxy.identity)
                lower, upper = proxy.bounds(state_of(proxy.identity) if proxy.moving else None)
                if all(a <= d and b >= c for a, b, c, d in zip(lower, upper, lo, hi)):
                    result.append((lower, upper))
        return result

    @staticmethod
    def swept(start, end, boxes):
        for bounds in boxes:
            a, b = start, end
            if isinstance(bounds, VehicleBounds):
                a, b = bounds.point(start), bounds.point(end)
                bounds = bounds.local
            (x, y, z), (east, top, south) = bounds
            # Extend the box down the capsule centerline to test the swept segment.
            if (
                segment_box_distance_squared(
                    a, b, (x, y - HEIGHT + RADIUS, z), (east, top - RADIUS, south)
                )
                < CONTACT_RADIUS_SQUARED
            ):
                return True
        return False

    @staticmethod
    def support(point, terrain, boxes):
        floor = terrain
        for bounds in boxes:
            x, y, z = point
            if isinstance(bounds, VehicleBounds):
                x, y, z = bounds.point(point)
                bounds = bounds.local
            (a, _, c), (b, top, d) = bounds
            if (
                top <= y + GROUND_EPSILON
                and max(a - x, 0, x - b) ** 2 + max(c - z, 0, z - d) ** 2 < RADIUS**2
            ):
                floor = max(floor, top)
        return floor

    def validate_spawn(self, point, state_of):
        if not self.contains(point):
            raise InvalidCollision("Pilot spawn is outside the Arrival patch")
        boxes = self.candidates(point, point, state_of)
        if self.swept(point, point, boxes) or (
            abs(point[1] - self.support(point, self.floor(point), boxes)) > GROUND_EPSILON
        ):
            raise InvalidCollision("Pilot spawn is blocked or unsupported")

    def path_clear(self, points, state_of, *, include_vehicle=True):
        for start, end in zip(points, points[1:]):
            boxes = self.candidates(start, end, state_of, include_vehicle=include_vehicle)
            if self.swept(start, end, boxes):
                return False
            length = math.dist(start, end)
            samples = max(1, math.ceil(length / (RADIUS / 2)))
            if samples > MAX_SWEEP_SAMPLES:
                return False
            for i in range(1, samples + 1):
                point = tuple(a + (b - a) * i / samples for a, b in zip(start, end))
                if point[1] < self.floor(point) - GROUND_EPSILON:
                    return False
        return True

    def validate(self, previous, proposed, duration, quiet_ticks, state_of):
        start, end = previous["position"], proposed["position"]
        if not self.contains(start) or not self.contains(end):
            raise InvalidCollision("Pilot outside supported Arrival collision coverage")
        start_terrain, end_terrain = self.floor(start), self.floor(end)
        boxes = self.candidates(start, end, state_of)
        if end[1] < end_terrain - GROUND_EPSILON or self.swept(end, end, boxes):
            raise InvalidCollision("Pilot endpoint penetrates terrain or an obstacle")
        start_support = self.support(start, start_terrain, boxes)
        end_support = self.support(end, end_terrain, boxes)
        grounded = abs(end[1] - end_support) <= GROUND_EPSILON
        was_grounded = abs(start[1] - start_support) <= GROUND_EPSILON
        if not grounded and end[1] - end_support > PILOT_JUMP_SPEED**2 / (2 * PILOT_GRAVITY) + (
            max(0, start[1] - start_support) + STEP_HEIGHT + GROUND_EPSILON
        ):
            raise InvalidCollision("Pilot lacks terrain or obstacle support")
        rises = end[1] - start[1]
        old_v, new_v = previous["linear_velocity"][1], proposed["linear_velocity"][1]
        if not grounded:
            if not duration:
                raise InvalidCollision("Unsupported pilot must advance simulation time")
            if abs(rises) <= 0.12 * duration + GROUND_EPSILON:
                quiet_ticks += proposed["tick"] - previous["tick"]
                if quiet_ticks > AIR_QUIET_TICKS:
                    raise InvalidCollision("Pilot remains stationary above its support")
            else:
                quiet_ticks = 0
            if not was_grounded:
                expected = max(-PILOT_FALL_SPEED, old_v - PILOT_GRAVITY * duration)
                descent = max(0, -expected * duration)
                can_land = start[1] - max(start_support, end_support) <= (descent + GROUND_EPSILON)
                ceiling = (start[0], start[1] + max(0, old_v * duration), start[2])
                can_hit_ceiling = (
                    old_v > 0 and abs(new_v) <= 0.1 and self.swept(start, ceiling, boxes)
                )
                if new_v > expected + 0.02 and not (can_land or can_hit_ceiling):
                    raise InvalidCollision("Unsupported pilot velocity does not follow gravity")
        else:
            quiet_ticks = 0
        if (
            was_grounded
            and grounded
            and rises > GROUND_EPSILON
            and (abs(end_terrain - end_support) <= GROUND_EPSILON)
        ):
            dx, dz = self.gradient(end)
            if 1 / math.sqrt(1 + dx * dx + dz * dz) < WALKABLE_Y:
                raise InvalidCollision("Pilot climbs a non-walkable terrain slope")
        if self.path_clear((start, end), state_of):
            return quiet_ticks, grounded
        if abs(rises) <= STEP_HEIGHT + GROUND_EPSILON and (was_grounded or grounded):
            corner = (start[0], end[1], start[2]) if rises > 0 else (end[0], start[1], end[2])
            if self.path_clear((start, corner, end), state_of):
                return quiet_ticks, grounded
        # A bounded change of direction can trace around an outside corner.
        # Test controller-informed midpoints as alternate geometric witnesses.
        for motion in (previous, proposed):
            vx, _, vz = motion["linear_velocity"]
            if motion is proposed:
                mid = (
                    end[0] - vx * duration / 2,
                    (start[1] + end[1]) / 2,
                    end[2] - vz * duration / 2,
                )
            else:
                mid = (
                    start[0] + vx * duration / 2,
                    (start[1] + end[1]) / 2,
                    start[2] + vz * duration / 2,
                )
            length = math.hypot(mid[0] - start[0], mid[2] - start[2]) + math.hypot(
                mid[0] - end[0], mid[2] - end[2]
            )
            if (
                self.contains(mid)
                and length <= PILOT_RUN_SPEED * duration + 1e-8
                and (self.path_clear((start, mid, end), state_of))
            ):
                return quiet_ticks, grounded
        raise InvalidCollision("Pilot path crosses terrain or an obstacle")
