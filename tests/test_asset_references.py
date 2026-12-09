"""Regression coverage for exact shipped paths and archive isolation."""

import tempfile
import unittest
from pathlib import Path

from engine.asset_paths import ASSET_ROOT
from game.world_manifest import load_manifest
from tools.validate_asset_references import active_files, exact_file, model_inventory


class AssetReferenceTests(unittest.TestCase):
    def test_wrong_case_and_missing_paths_fail_even_on_case_insensitive_filesystems(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "vehicles").mkdir()
            actual = root / "vehicles/TC167.glb"
            actual.touch()
            self.assertEqual(exact_file(root, "vehicles/TC167.glb"), actual)
            for invalid in ("vehicles/tc167.glb", "Vehicles/TC167.glb", "vehicles/missing.glb"):
                with self.subTest(path=invalid), self.assertRaisesRegex(ValueError, "Missing file"):
                    exact_file(root, invalid)

    def test_shipped_models_keep_their_logical_ids_and_match_active_sources(self):
        paths, roles, unfinished = model_inventory()
        self.assertFalse(unfinished)
        self.assertEqual(roles[ASSET_ROOT / "models/vehicles/ATAT_773.glb"], {"trolley"})
        self.assertEqual(roles[ASSET_ROOT / "models/vehicles/jeep_white.glb"], {"jeep"})
        self.assertEqual(roles[ASSET_ROOT / "models/vehicles/TC167.glb"], {"tc167"})
        self.assertEqual(paths[ASSET_ROOT / "models/buildings/bakers_shop.glb"], "building")
        self.assertEqual(roles[ASSET_ROOT / "models/characters/baker_bob.glb"], {"baker_bob"})
        self.assertIn(ASSET_ROOT / "models/archives/pilot.glb", paths)
        active = active_files(ASSET_ROOT / "models", ".glb")
        self.assertNotIn(Path("archives/pilot.glb"), active)
        self.assertNotIn(Path("test/hierarchy_test.glb"), active)
        world = load_manifest(ASSET_ROOT / "worlds/arrival/world.json")
        actors = {entity.identity: entity.asset.path.name for entity in world.entities}
        self.assertEqual(actors["hangar-jeep"], "jeep_white.glb")
        self.assertEqual(actors["pilot_01"], "female_pilot.glb")
        self.assertEqual(actors["tc167"], "TC167.glb")
