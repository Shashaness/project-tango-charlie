"""Focused acceptance of a staged BSDK flat-building package."""
import math
import unittest

from distributed.catalog import load_catalog, load_collision
from distributed.collision import CollisionWorld
from distributed.interior import Navigation
from game.building_definitions import BUILDINGS
from game.building_mode import load_room
from game.building_package import package_for


@unittest.skipUnless(package_for(), "Set PTC_BUILDING_MANIFEST to a compiled building package")
class AuthoredBuildingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package, _ = package_for()
        cls.definition = BUILDINGS[cls.package["room"]["building"]]
        cls.world = CollisionWorld(load_collision())
        cls.nav = Navigation(cls.package["room"])

    def test_canonical_walls_and_authority_boundary_reject_crossings(self):
        for name, low, high, _, _ in self.package["collision"]:
            dimensions = [high[i] - low[i] for i in (0, 2)]
            axis = (0, 2)[dimensions.index(min(dimensions))]
            midpoint = [(a + b) / 2 for a, b in zip(low, high)]
            midpoint[1] = 0.0
            for distance in (0.2, 1.0):
                start, end = midpoint.copy(), midpoint.copy()
                start[axis], end[axis] = low[axis] - distance, high[axis] + distance
                with self.subTest(proxy=name, distance=distance):
                    self.assertFalse(self.world.path_clear([start, end], self.locked))
        self.world.validate_spawn(self.definition.exit_position, self.locked)

    @staticmethod
    def locked(_):
        return {"locked": True, "progress": 0.0}

    def test_inside_masks_and_routes(self):
        for obstacle in self.nav.obstacles:
            low, high = obstacle
            z = (low[1] + high[1]) / 2
            self.assertFalse(self.nav.clear((low[0] - 0.01, z), (high[0] + 0.01, z)))
        for name in self.nav.markers:
            self.assertTrue(self.nav.route(self.nav.entry, name), name)
        self.assertEqual(set(self.nav.markers), set(self.definition.activities))

    def test_visual_selection_and_compatibility(self):
        room = load_room(self.definition, authoritative=True)
        for names, allowed in zip(room.scopes, ("exterior", "interior"), strict=True):
            self.assertTrue(names)
            for name in names:
                tags = room.interior.find_node(name).extras
                self.assertIn(tags["ptc_visibility"], {allowed, "shared"})
                self.assertNotIn("collision", tags["ptc_roles"])
        self.assertEqual(room.definition.camera_obstruction.name, "UNRESTRICTED")
        self.assertTrue(math.isclose(room.entry[1], self.nav.height, abs_tol=2e-6))
        _, rows = load_catalog()
        self.assertIn("building_portal", rows[self.definition.identity]["capabilities"])
