"""Static SDK vehicle assets and their authored mechanical hierarchy."""

from copy import deepcopy
from functools import lru_cache
from itertools import product

import numpy as np

from engine.gltf_loader import AssetError, build_model, decode_base_colors, read_glb


def load_vehicle(path, *, decode_images=True):
    """Load rigid vehicle geometry in the exported Y-up coordinate frame."""
    try:
        document, binary = read_glb(path)
        tagged = any(
            isinstance(extras, dict) and "ptc_vehicle_version" in extras
            for extras in (node.get("extras") for node in document["nodes"])
        )
        if not tagged or not document.get("textures"):
            return build_model(document, binary, convert_coordinates=False)
        rigid = deepcopy(document)
        colors = decode_base_colors(document, binary, rigid, decode_images=decode_images)
        model = build_model(rigid, binary, convert_coordinates=False)
        textures = tuple(
            colors[primitive["material"]] if "material" in primitive else None
            for mesh in document["meshes"]
            for primitive in mesh["primitives"]
        )
        if any(
            texture is not None and primitive.texcoords is None
            for texture, primitive in zip(textures, model.primitives, strict=True)
        ):
            raise AssetError("Textured vehicles require TEXCOORD_0.")
        if decode_images:
            model.base_color_textures = textures
        return model
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        raise AssetError(f"{path}: {error}") from error


def sdk_components(model):
    """Validate the generic v1 contract and index components by semantic ID."""
    if len(model.roots) != 1:
        raise AssetError("SDK vehicle requires one root")
    root = model.roots[0]
    if (
        root.extras.get("ptc_vehicle_version") != 1
        or root.extras.get("ptc_role") != "root"
        or root.meshes
        or not np.allclose(root.base_matrix, np.eye(4), atol=1e-5)
    ):
        raise AssetError("SDK vehicle root must be a mesh-free, identity v1 root")
    dimensions = root.extras.get("ptc_dimensions")
    if (
        not isinstance(dimensions, list)
        or len(dimensions) != 3
        or any(
            type(value) not in (float, int) or not np.isfinite(value) or value <= 0
            for value in dimensions
        )
    ):
        raise AssetError("SDK vehicle requires positive reference width, length and height")

    mass = root.extras.get("ptc_mass_kg")
    if type(mass) not in (float, int) or not np.isfinite(mass) or mass < 0:
        raise AssetError("SDK vehicle mass must be finite and nonnegative")

    visual_parents = {
        "body": "root",
        "interior": "root",
        "wheel_visual": "wheel_spin",
        "mechanical_visual": "joint",
    }
    mechanical = {
        "root",
        "wheel_hub",
        "wheel_spin",
        "driver_seat",
        "passenger_seat",
        "entry",
        "exit",
        "camera",
        "operator",
        "attachment",
        "collision",
        "cargo",
        "joint",
    }
    components = {}
    visual_count = 0
    for node in model.nodes:
        identity, role = node.extras.get("ptc_id"), node.extras.get("ptc_role")
        if not isinstance(identity, str) or not identity.strip() or identity in components:
            raise AssetError(f"{node.name}: missing or duplicate SDK semantic ID")
        components[identity] = node
        parent_role = node.parent.extras.get("ptc_role") if node.parent else None
        if role in visual_parents:
            if not node.meshes or node.children or parent_role != visual_parents[role]:
                raise AssetError(f"{identity}: invalid SDK visual hierarchy")
            visual_count += 1
            continue
        if role not in mechanical or node.meshes or (role == "root" and node is not root):
            raise AssetError(f"{identity}: invalid SDK mechanical component")
        basis = node.base_matrix[:3, :3]
        if role == "cargo":
            cargo_volume(node)
        elif role == "collision":
            if abs(np.linalg.det(basis)) <= 1e-10:
                raise AssetError(f"{identity}: collision box must have positive volume")
        elif not np.allclose(basis.T @ basis, np.eye(3), atol=1e-5) or np.linalg.det(basis) <= 0:
            raise AssetError(f"{identity}: mechanical transforms must be rigid")
        if role == "wheel_spin" and parent_role != "wheel_hub":
            raise AssetError(f"{identity}: spin pivot requires a wheel hub parent")
        if role == "wheel_hub":
            spins = [n for n in node.children if n.extras.get("ptc_role") == "wheel_spin"]
            if len(spins) != 1 or not any(
                child.extras.get("ptc_role") == "wheel_visual" for child in spins[0].children
            ):
                raise AssetError(f"{identity}: expected one spin pivot and a wheel visual")
            for key in ("ptc_rotation_axis", "ptc_steering_axis", "ptc_suspension_axis"):
                axis = node.extras.get(key)
                if (
                    not isinstance(axis, list)
                    or len(axis) != 3
                    or any(type(v) not in (int, float) or not np.isfinite(v) for v in axis)
                    or np.linalg.norm(axis) < 1e-6
                ):
                    raise AssetError(f"{identity}: invalid {key}")
            for key in ("ptc_radius", "ptc_width", "ptc_suspension_travel"):
                value = node.extras.get(key)
                if (
                    type(value) not in (int, float)
                    or not np.isfinite(value)
                    or value < 0
                    or (value == 0 and key != "ptc_suspension_travel")
                ):
                    raise AssetError(f"{identity}: invalid {key}")
            low = node.extras.get("ptc_steering_min")
            high = node.extras.get("ptc_steering_max")
            if (
                type(low) not in (int, float)
                or type(high) not in (int, float)
                or not -180 <= low <= 0 <= high <= 180
            ):
                raise AssetError(f"{identity}: invalid steering limits")
    if not visual_count:
        raise AssetError("SDK vehicle requires visible geometry")
    return components


@lru_cache(maxsize=16)
def static_vehicle(path, *, decode_images=True):
    model = load_vehicle(path, decode_images=decode_images)
    return model, sdk_components(model)


@lru_cache(maxsize=16)
def static_vehicle_geometry(path):
    """Resolve visible bounds, contact datum, and optional authored box envelope."""
    model, components = static_vehicle(path, decode_images=False)
    lower, upper = model.bounds()
    wheel_bottoms = []
    boxes = []
    for node in components.values():
        matrix = node.world_matrix
        role = node.extras["ptc_role"]
        if role == "wheel_visual":
            for index in node.meshes:
                y = model.primitives[index].positions @ matrix[1, :3] + matrix[1, 3]
                wheel_bottoms.append(y.min())
        elif role == "collision":
            corners = np.array(list(product((-1, 1), repeat=3)))
            boxes.append(corners @ matrix[:3, :3].T + matrix[:3, 3])
    ground_y = min(wheel_bottoms, default=lower[1])
    if boxes:
        points = np.concatenate(boxes)
        collision = points.min(axis=0), points.max(axis=0)
    else:
        collision = np.maximum(lower, (lower[0], ground_y, lower[2])), upper
    return (lower, upper), ground_y, collision


def cargo_volume(node):
    """Return a vehicle-local transform from a unit box to a cargo region."""
    name = node.extras.get("ptc_display_name")
    matrix = node.world_matrix
    basis = matrix[:3, :3]
    half = np.linalg.norm(basis, axis=0)
    if (
        node.meshes
        or node.children
        or node.parent is None
        or node.parent.extras.get("ptc_role") != "root"
        or not isinstance(name, str)
        or not name.strip()
        or not np.isfinite(matrix).all()
        or np.any(half < 1e-6)
        or not np.allclose((basis / half).T @ (basis / half), np.eye(3), atol=1e-5)
    ):
        raise AssetError(f"{node.name}: invalid cargo volume")
    return name, matrix.copy()


def cargo_volumes(model):
    return {
        node.extras["ptc_id"]: cargo_volume(node)
        for node in model.nodes
        if node.extras.get("ptc_role") == "cargo"
    }
