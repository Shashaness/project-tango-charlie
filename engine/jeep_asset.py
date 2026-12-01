"""Bind the Jeep's rigid GLB nodes to suspension, steering, and tire motion."""

import math
from functools import lru_cache

import numpy as np

from engine.asset_paths import asset_path
from engine.vehicle_asset import cargo_volumes, coupling_anchors, load_vehicle
from game.ground_vehicle import DriveParameters, GroundVehicle, MechanicalLayout

WHEEL_IDS = ("FL", "FR", "RL", "RR")
ANCHOR_ROLES = {
    "DriverSeat": "driver_seat",
    "Entry.L": "entry",
    "Entry.R": "entry",
    "Exit.L": "exit",
    "Exit.R": "exit",
}


def load_jeep(path=None, *, decode_images=True):
    return load_vehicle(path or asset_path("models/vehicles/jeep_white.glb"), decode_images=decode_images)


def contract_components(model):
    """Resolve validated v1 Jeep components, or defer to legacy names."""
    result = _tagged_contract(model)
    return result[:3] if result else None


def _tagged_contract(model):
    roots = [node for node in model.nodes if "ptc_vehicle_version" in node.extras]
    if not roots:
        return None
    root = roots[0]
    if (
        roots != model.roots
        or len(roots) != 1
        or root.meshes
        or root.extras["ptc_vehicle_version"] != 1
        or root.extras.get("ptc_controller") != "jeep"
        or root.extras.get("ptc_role") != "root"
        or not np.allclose(root.base_matrix, np.eye(4), atol=1e-5)
    ):
        raise ValueError("Expected a single identity PTC v1 Jeep mechanical root")
    components = {}
    for node in model.nodes:
        identity = node.extras.get("ptc_id")
        if not isinstance(identity, str) or not identity.strip() or identity in components:
            raise ValueError("Missing or duplicate vehicle semantic ID")
        components[identity] = node

    def component(identity, role, parent):
        node = components.get(identity)
        if not node or node.parent is not parent or node.extras.get("ptc_role") != role:
            raise ValueError(f"Expected {role} component {identity} under {parent.name}")
        if node.meshes:
            raise ValueError(f"Mechanical component {identity} must be an empty node")
        return node

    anchors = {name: component(name, role, root) for name, role in ANCHOR_ROLES.items()}
    hubs = [component(name, "wheel_hub", root) for name in WHEEL_IDS]
    wheels = [
        component(f"{name}.spin", "wheel_spin", hub)
        for name, hub in zip(WHEEL_IDS, hubs, strict=True)
    ]
    if sum(n.extras.get("ptc_role") == "wheel_hub" for n in model.nodes) != len(WHEEL_IDS):
        raise ValueError("The Jeep controller requires four wheel hubs")
    for index, (hub, spin) in enumerate(zip(hubs, wheels, strict=True)):
        if (
            not np.allclose(hub.base_matrix[:3, :3], np.eye(3), atol=1e-5)
            or not np.allclose(spin.base_matrix[:3, :3], np.eye(3), atol=1e-5)
            or hub.extras.get("ptc_steers") is not (index < 2)
            or hub.extras.get("ptc_rotation_axis") != [1, 0, 0]
            or hub.extras.get("ptc_steering_axis") != [0, 0, 1]
            or hub.extras.get("ptc_suspension_axis") != [0, 0, 1]
        ):
            raise ValueError(f"{hub.name} differs from the Jeep controller's mechanical layout")
        if not any(n.extras.get("ptc_role") == "wheel_visual" and n.meshes for n in spin.children):
            raise ValueError(f"{spin.name} needs wheel geometry")
    cargo_volumes(model)
    coupling_anchors(model)
    layout = mechanical_layout(model, hubs, components.get("chassis_collision"))
    return anchors, hubs, wheels, layout


def mechanical_layout(model, hubs, collider=None):
    root = model.roots[0]
    centers = tuple(tuple(hub.base_matrix[:3, 3]) for hub in hubs)
    fl, fr, rl, rr = np.asarray(centers)
    if (
        min(fl[0] - fr[0], rl[0] - rr[0], fl[2] - rl[2], fr[2] - rr[2]) <= 1e-5
        or np.linalg.matrix_rank(np.asarray(centers)[:, [0, 2]] - fl[[0, 2]], tol=1e-5) < 2
    ):
        raise ValueError("Jeep hubs must form a four-wheel footprint in FL, FR, RL, RR order")

    p = DriveParameters()
    height = GroundVehicle.body_top - GroundVehicle.body_bottom
    dimensions = (GroundVehicle.half_width * 2, GroundVehicle.half_length * 2, height)
    if "ptc_vehicle_version" in root.extras:
        dimensions = root.extras.get("ptc_dimensions")
        if (
            not isinstance(dimensions, (list, tuple))
            or len(dimensions) != 3
            or any(
                type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                for value in dimensions
            )
        ):
            raise ValueError("Jeep dimensions must be positive finite width, length and height")
    width, length, height = dimensions
    center = (0, GroundVehicle.body_bottom + height / 2, 0)
    half = (width / 2, height / 2, length / 2)
    if collider is not None:
        matrix = collider.base_matrix
        diagonal = np.diag(matrix[:3, :3])
        if (
            collider.parent is not root
            or collider.meshes
            or collider.extras.get("ptc_role") != "collision"
            or np.any(diagonal <= 0)
            or not np.allclose(matrix[:3, :3], np.diag(diagonal), atol=1e-5)
        ):
            raise ValueError("Jeep chassis_collision must be an axis-aligned box under the root")
        center, half = tuple(matrix[:3, 3]), tuple(diagonal)

    if "ptc_vehicle_version" not in root.extras:
        return MechanicalLayout(
            centers,
            (p.wheel_radius,) * 4,
            (0.41,) * 4,
            (p.suspension,) * 4,
            center,
            half,
            ((-p.steering_angle, p.steering_angle),) * 2,
        )

    def wheel_value(hub, key):
        value = hub.extras.get(key)
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{hub.name}: {key} must be a finite number")
        return value

    radii, widths, travel, limits = [], [], [], []
    for hub in hubs:
        radius = wheel_value(hub, "ptc_radius")
        width = wheel_value(hub, "ptc_width")
        stroke = wheel_value(hub, "ptc_suspension_travel")
        low = wheel_value(hub, "ptc_steering_min")
        high = wheel_value(hub, "ptc_steering_max")
        if radius <= 0 or width <= 0 or stroke < 0 or not -180 <= low <= 0 <= high <= 180:
            raise ValueError(f"{hub.name}: invalid wheel dimensions, travel or steering limits")
        if hub.extras["ptc_steers"] and not -90 < low <= 0 <= high < 90:
            raise ValueError(f"{hub.name}: Jeep steering limits must be within 90 degrees")
        radii.append(radius)
        widths.append(width)
        travel.append(stroke)
        limits.append((math.radians(low), math.radians(high)))
    return MechanicalLayout(
        centers, tuple(radii), tuple(widths), tuple(travel), center, half, tuple(limits)
    )


@lru_cache(maxsize=16)
def jeep_mechanics(path=None):
    model = load_jeep(path, decode_images=False)
    contract = _tagged_contract(model)
    if contract:
        anchors, _, _, layout = contract
    else:
        anchors = {name: model.find_node(name) for name in ANCHOR_ROLES}
        hubs = [model.find_node("Hub." + name) for name in WHEEL_IDS]
        layout = mechanical_layout(model, hubs)
    return {name: tuple(node.world_matrix[:3, 3]) for name, node in anchors.items()}, layout


def jeep_access_points(path=None):
    return jeep_mechanics(path)[0]


class JeepVisual:
    def __init__(self, path=None):
        self.model = load_jeep(path)
        contract = contract_components(self.model)
        if contract:
            _, self.hubs, self.wheels = contract
        else:
            self.hubs = [self.model.find_node("Hub." + name) for name in WHEEL_IDS]
            self.wheels = [self.model.find_node("Wheel." + name) for name in WHEEL_IDS]

    def pose(self, vehicle):
        vertical = vehicle.model_matrix()[1, :3]
        for index, ((x, z), hub, wheel) in enumerate(
            zip(
                vehicle.axles,
                self.hubs,
                self.wheels,
                strict=True,
            )
        ):
            height = (vehicle.wheel_heights[index] - x * vertical[0] - z * vertical[2]) / vertical[
                1
            ]
            heading = vehicle.wheel_steering(index) / 2
            hub.set_pose((x, height, z), (0, math.sin(heading), 0, math.cos(heading)))
            spin = vehicle.wheel_spin[index] / 2
            wheel.set_delta(rotation=(math.sin(spin), 0, 0, math.cos(spin)))
        return np.asarray(vehicle.model_matrix())


@lru_cache(maxsize=16)
def jeep_cargo_volumes(path=None):
    return cargo_volumes(load_jeep(path, decode_images=False))
