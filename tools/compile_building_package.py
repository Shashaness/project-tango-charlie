"""Compile an authored, axis-aligned, flat room and its Arrival collision overlay."""

import argparse
import json
import math
import shutil
from pathlib import Path

import numpy as np

from distributed.catalog import load_collision
from distributed.collision import GROUND_EPSILON, CollisionWorld, InvalidCollision
from distributed.interior import Navigation, planar
from engine.gltf_loader import load_glb
from game.building_definitions import BUILDINGS
from game.building_package import file_digest
from game.pilot_limits import PILOT_EYE_HEIGHT, PILOT_RADIUS


def require(valid, message):
    if not valid:
        raise ValueError(message)


def bounds(model, node, *, box=False):
    points = np.concatenate([model.primitives[i].positions for i in node.meshes])
    points = points @ node.world_matrix[:3, :3].T + node.world_matrix[:3, 3]
    low, high = points.min(axis=0), points.max(axis=0)
    require(all(high > low), f"{node.name}: degenerate mesh bounds")
    if box:
        mapped = np.isclose(points, high, atol=2e-6, rtol=0)
        require(
            np.all(mapped | np.isclose(points, low, atol=2e-6, rtol=0))
            and len(np.unique(mapped, axis=0)) == 8,
            f"{node.name}: expected an axis-aligned box with all eight corners",
        )
    return [low.tolist(), high.tolist()]


def wall_ring(walls):
    """Check an axis-aligned, four-sided enclosure with one split side."""
    groups = {}
    for name, box in walls.items():
        lo, hi = np.array(box)
        axis = min((0, 2), key=lambda i: hi[i] - lo[i])
        midpoint = (lo[axis] + hi[axis]) / 2
        match = next(
            (key for key in groups if key[0] == axis and abs(key[1] - midpoint) <= 2e-6),
            (axis, midpoint),
        )
        groups.setdefault(match, []).append((name, box))
    require(
        sorted(key[0] for key in groups) == [0, 0, 2, 2]
        and sorted(map(len, groups.values())) == [1, 1, 1, 2],
        "Expected four rectangular wall sides, exactly one split by a portal",
    )
    for (axis, _), group in groups.items():
        corners = [
            any(
                np.all(np.minimum(a[1], b[1]) > np.maximum(a[0], b[0]))
                for _, a in group
                for _, b in other
            )
            for (other_axis, _), other in groups.items()
            if other_axis != axis
        ]
        require(all(corners), f"Open exterior corner at {group[0][0]}")
    axis, group = next((axis, group) for (axis, _), group in groups.items() if len(group) == 2)
    span = 2 - axis
    (_, a), (_, b) = sorted(group, key=lambda row: row[1][0][span])
    require(b[0][span] - a[1][span] > 2 * PILOT_RADIUS, "Portal gap is too narrow")
    low, high = np.maximum(a[0], b[0]), np.minimum(a[1], b[1])
    low[span], high[span] = a[1][span], b[0][span]
    require(np.all(high > low), "Portal wall segments do not share thickness and height")
    return low.tolist(), high.tolist(), axis


def compile_manifest(source):
    digest = file_digest(source)
    model = load_glb(source, convert_coordinates=False, load_base_color_textures=True)
    require(len(model.roots) == 1, "Expected a single building root")
    root = model.roots[0]
    tags = root.extras
    identity = tags.get("ptc_building_id")
    require(
        tags.get("ptc_schema") == "ptc.building@1" and identity in BUILDINGS,
        "Unrecognized building schema or definition",
    )
    definition = BUILDINGS[identity]
    require(
        definition.yaw == 0
        and np.allclose(root.world_matrix, np.eye(4))
        and tags.get("ptc_movement_profile", "walk_only") == "walk_only"
        and tags.get("ptc_collision_profile", "flat_v1") == "flat_v1",
        "This package profile requires a walk-only flat room and an aligned root",
    )
    exterior, interior = [], []
    walls, obstacles, markers, endpoints, doors = {}, {}, {}, {}, {}
    identities = set()
    support = None
    portal_ids = set()
    nodes = [node for node in model.nodes if node is not root]
    spaces = [
        node.extras.get("ptc_id")
        for node in nodes
        if not node.meshes and json.loads(node.extras.get("ptc_roles", "[]")) == ["space"]
    ]
    require(len(spaces) == 1 and spaces[0] not in (None, "exterior"), "Expected one interior space")
    space = spaces[0]
    for node in nodes:
        meta = node.extras
        code = meta.get("ptc_id")
        require(
            isinstance(code, str) and code and code not in identities, "Missing or duplicate ID"
        )
        identities.add(code)
        roles = set(json.loads(meta["ptc_roles"]))
        region = meta.get("ptc_space_id")
        if "visual" in roles:
            scope = meta.get("ptc_visibility")
            require(
                node.meshes and scope in {"exterior", "interior", "shared"},
                f"{code}: invalid visual",
            )
            require("collision" not in roles, f"{code}: collision must be a separate mesh")
            if scope in {"exterior", "shared"}:
                exterior.append(node.name)
            if scope in {"interior", "shared"}:
                require(scope == "shared" or region == space, f"{code}: invalid interior scope")
                interior.append(node.name)
        if "support" in roles:
            require(support is None and region == space and node.meshes, "Expected one floor mesh")
            support = node
        if "collision" in roles:
            mask = set(json.loads(meta["ptc_collision_mask"]))
            require(
                node.meshes
                and meta.get("ptc_proxy_kind") == "box"
                and "pedestrian" in mask
                and mask <= {"pedestrian", "vehicle", "camera", "interaction"}
                and region in (space, "exterior"),
                f"{code}: unsupported collision assignment",
            )
            (walls if region == "exterior" else obstacles)[code] = bounds(model, node, box=True)
        if "workstation" in roles:
            require(
                not node.meshes
                and region == space
                and meta.get("ptc_anchor_role") == "workstation",
                f"{code}: invalid workstation anchor",
            )
            markers[code] = node.world_matrix[:3, 3].tolist()
        if "ptc_portal_id" in meta:
            portal_ids.add(meta["ptc_portal_id"])
            side = meta.get("ptc_side")
            require(
                side in ("inside", "outside")
                and region == (space if side == "inside" else "exterior"),
                f"{code}: inconsistent portal side",
            )
            if "door" in roles:
                require(
                    side not in doors
                    and node.meshes
                    and meta["ptc_visibility"] == ("interior" if side == "inside" else "exterior"),
                    f"{code}: invalid door representation",
                )
                doors[side] = code
            else:
                purpose = meta.get("ptc_anchor_role")
                require(
                    not node.meshes
                    and "anchor" in roles
                    and purpose in ("approach", "arrival")
                    and (side, purpose) not in endpoints,
                    f"{code}: invalid portal endpoint",
                )
                transform = node.world_matrix
                direction = transform[:3, 2]
                require(
                    abs(direction[1]) < 2e-6 and abs(np.linalg.norm(direction) - 1) < 2e-6,
                    f"{code}: expected a unit horizontal forward axis",
                )
                endpoints[side, purpose] = (transform[:3, 3].tolist(), direction.tolist())
    require(
        len(portal_ids) == 1 and len(doors) == 2 and len(endpoints) == 4,
        "A complete logical portal is required",
    )
    require(
        support is not None and obstacles and set(markers) == set(definition.activities),
        "Missing support, furnishings or configured workstations",
    )
    floor = bounds(model, support, box=True)
    low, high, axis = wall_ring(walls)
    center = [(a + b) / 2 for a, b in zip(low, high)]
    center[1] = PILOT_EYE_HEIGHT
    offset = np.array(definition.position)
    outside_approach = endpoints["outside", "approach"][0]
    outside_arrival, exit_direction = endpoints["outside", "arrival"]
    inside_approach = endpoints["inside", "approach"][0]
    inside_arrival, direction = endpoints["inside", "arrival"]
    require(
        all(
            (outer[axis] - center[axis]) * (inner[axis] - center[axis]) < 0
            for outer, inner in (
                (outside_approach, inside_arrival),
                (outside_arrival, inside_approach),
            )
        ),
        "Endpoints do not straddle the opening",
    )
    outer_world = CollisionWorld(load_collision(include_buildings=False))

    def locked(_):
        return {"locked": True, "progress": 0.0}

    for n, point in (("outside approach", outside_approach), ("outside arrival", outside_arrival)):
        try:
            outer_world.validate_spawn(tuple(np.asarray(point) + offset), locked)
        except InvalidCollision as exc:
            raise ValueError(f"{n}: {exc}") from exc
    for n, point in (("inside approach", inside_approach), ("inside arrival", inside_arrival)):
        require(abs(point[1] - floor[1][1]) <= GROUND_EPSILON, f"{n}: unsupported endpoint height")
    for name, (bottom, top) in walls.items():
        xs, zs = (np.linspace(bottom[i], top[i], 9) for i in (0, 2))
        require(
            all(
                bottom[1] + offset[1]
                <= outer_world.height(x + offset[0], z + offset[2])
                <= top[1] + offset[1]
                for x in xs
                for z in zs
            ),
            f"{name}: exterior wall does not meet Arrival terrain",
        )
    for start, end in ((outside_approach, inside_arrival), (inside_approach, outside_arrival)):
        fraction = (center[axis] - start[axis]) / (end[axis] - start[axis])
        crossing = start[2 - axis] + fraction * (end[2 - axis] - start[2 - axis])
        require(low[2 - axis] < crossing < high[2 - axis], "Portal sweep misses the opening")
        require(
            not outer_world.swept(start, end, walls.values()), "Authored portal sweep is obstructed"
        )
    room = dict(
        version=1,
        asset_sha256=digest,
        building=identity,
        zone="shop-floor",
        floor=floor,
        door=[inside_approach[0], inside_approach[1] + PILOT_EYE_HEIGHT, inside_approach[2]],
        approach=inside_approach,
        entry=inside_arrival,
        direction=direction,
        markers=markers,
        obstacles=obstacles,
    )
    nav = Navigation(room)
    require(
        nav.clear(planar(inside_approach), nav.entry)
        and all(nav.route(nav.entry, code) is not None for code in markers),
        "Portal or workstation routes fail room navigation",
    )
    # The boundary is an authority fence across the cleared opening. The T
    # transition validates both poses and never submits an exterior sweep through it.
    overlay = [
        [
            f"{identity}:{name}",
            (np.array(a) + offset).tolist(),
            (np.array(b) + offset).tolist(),
            [0, 0, 0],
            False,
        ]
        for name, (a, b) in walls.items()
    ]
    overlay.append(
        [
            f"{identity}:portal-boundary",
            (np.array(low) + offset).tolist(),
            (np.array(high) + offset).tolist(),
            [0, 0, 0],
            False,
        ]
    )
    trigger = center.copy()
    outward = 1 if outside_arrival[axis] > center[axis] else -1
    trigger[axis] = (high[axis] if outward > 0 else low[axis]) + outward * (PILOT_RADIUS + 0.02)
    return dict(
        version=1,
        room=room,
        floor_node=support.name,
        exterior=exterior,
        interior=interior,
        portal_center=(np.array(trigger) + offset).tolist(),
        portal_plane=(np.array(center) + offset).tolist(),
        outside_approach=(np.array(outside_approach) + offset).tolist(),
        exit_position=(np.array(outside_arrival) + offset).tolist(),
        exit_yaw=math.degrees(math.atan2(exit_direction[0], exit_direction[2])),
        collision=overlay,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package = compile_manifest(args.source)
    args.output.mkdir()
    asset = args.output / "building.glb"
    shutil.copyfile(args.source, asset)
    require(file_digest(asset) == package["room"]["asset_sha256"], "Source changed during staging")
    (args.output / "manifest.json").write_text(json.dumps(package, indent=2, sort_keys=True) + "\n")
    print(args.output / "manifest.json")


if __name__ == "__main__":
    main()
