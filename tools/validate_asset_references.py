"""Audit shipped model references and exact capitalization. Run as a module."""

import json
from pathlib import Path

from engine.asset_paths import ASSET_ROOT, PROJECT_ROOT
from engine.gltf_loader import load_glb
from engine.jeep_asset import load_jeep
from engine.pilot_asset import PilotAsset
from engine.vehicle_asset import static_vehicle
from game.authored_transformation import AuthoredTransformationController
from game.building_definitions import BUILDINGS
from game.building_mode import load_room
from game.world_manifest import load_manifest
from tools.validate_environment_assets import validate_environment

ARCHIVES = {"archive", "archives"}
LEGACY_PILOT = "assets/models/archives/pilot.glb"


def exact_file(root, relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or ".." in parts:
        raise ValueError(f"Expected a project-relative file: {relative}")
    path = root
    for part in parts:
        if not path.is_dir() or part not in {entry.name for entry in path.iterdir()}:
            raise ValueError(f"Missing file or incorrect capitalization: {relative}")
        path /= part
    if not path.is_file():
        raise ValueError(f"Expected a file: {relative}")
    return path


def active_files(root, suffix):
    return {
        path.relative_to(root)
        for category in root.iterdir()
        if category.is_dir() and category.name not in ARCHIVES | {"test"}
        for path in category.iterdir()
        if path.is_file() and path.suffix == suffix
    }


def model_inventory():
    """Resolve every shipped manifest and recovery vehicle without scanning archives."""
    manifest_root = ASSET_ROOT / "worlds"
    paths = {}
    roles = {}
    for manifest in sorted(manifest_root.glob("*/world*.json")):
        data = json.loads(manifest.read_text())
        for asset_id, spec in data["assets"].items():
            reference = spec["path"]
            path = exact_file(PROJECT_ROOT, reference)
            if set(path.relative_to(ASSET_ROOT / "models").parts) & ARCHIVES:
                if (asset_id, reference) != ("pilot", LEGACY_PILOT):
                    raise ValueError(f"{manifest.name}: unexpected archive reference {reference}")
            paths[path] = spec["type"]
            roles.setdefault(path, set()).add(asset_id)
        load_manifest(manifest)
    for manifest in sorted(manifest_root.glob("*/recovery.json")):
        for asset_id, spec in json.loads(manifest.read_text()).get("sdk_vehicles", {}).items():
            path = exact_file(PROJECT_ROOT, spec["path"])
            if set(path.relative_to(ASSET_ROOT / "models").parts) & ARCHIVES:
                raise ValueError(f"{manifest.name}: unexpected archive vehicle {path}")
            paths[path] = "sdk_vehicle"
            roles.setdefault(path, set()).add(asset_id)

    runtime_only = set()
    for building in BUILDINGS.values():
        for reference, kind in (
            (building.exterior, "building"),
            (building.interior, "building"),
            (building.actor_asset, "character"),
        ):
            path = exact_file(ASSET_ROOT, reference)
            runtime_only.add(path)
            paths[path] = kind
            roles.setdefault(path, set()).add(path.stem)
    model_root = ASSET_ROOT / "models"
    source_root = ASSET_ROOT / "blender"
    active = active_files(model_root, ".glb")
    sources = active_files(source_root, ".blend")
    for model in active:
        # Bakery runtime GLBs ship independently of the owner's protected Blender files.
        if model_root / model not in runtime_only:
            exact_file(source_root, model.with_suffix(".blend"))
    declared = {path.relative_to(model_root) for path in paths}
    if active != {path for path in declared if path.parts[0] not in ARCHIVES}:
        raise ValueError("Active models and model declarations differ")
    unfinished = sources - {path.with_suffix(".blend") for path in active}
    return paths, roles, unfinished


def main():
    paths, roles, unfinished = model_inventory()
    for path, kind in sorted(paths.items()):
        if kind == "aircraft":
            AuthoredTransformationController(model=load_glb(path))
        elif kind == "character":
            PilotAsset(path)
        elif kind == "ground_vehicle":
            load_jeep(path)
        elif kind == "sdk_vehicle":
            static_vehicle(path)
        elif kind != "building":
            validate_environment(path.stem, path)
        print(f"{path.relative_to(PROJECT_ROOT)} ({', '.join(sorted(roles[path]))})")
    for building in BUILDINGS.values():
        load_room(building, authoritative=True)
    for source in sorted(unfinished):
        print(f"Authoring only: assets/blender/{source}")


if __name__ == "__main__":
    main()
