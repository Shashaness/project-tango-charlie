import unittest

from game.items import Container, Item, ItemRegistry, Location, Product, Slot


class ItemRegistryTests(unittest.TestCase):
    def setUp(self):
        self.battery = Product(
            "battery",
            "Battery",
            "Power module",
            "power",
            None,
            1,
            1,
            1,
            None,
            True,
            ("atat",),
        )
        self.card = Product(
            "card", "Card", "Credential", "access", None, None, None, None, None, True
        )
        self.registry = ItemRegistry({p.part_number: p for p in (self.battery, self.card)})
        self.world = Location(Slot.WORLD)
        self.hand = Location(Slot.CARRIED, "pilot")
        self.main = Location(Slot.VEHICLE, "jeep-1", "main")
        self.side = Location(Slot.VEHICLE, "jeep-1", "side")
        self.second = Location(Slot.VEHICLE, "jeep-2", "main")
        self.bay = Location(Slot.INSTALLED, "trolley", "battery")
        self.registry.containers = {
            rule.location: rule
            for rule in (
                Container(self.hand, "Hands", max_count=1),
                Container(self.main, "Main"),
                Container(self.side, "Side"),
                Container(self.second, "Main"),
                Container(self.bay, "Battery", "atat", 1),
            )
        }
        self.registry.restore(
            {
                "a": Item("a", "battery", self.world, (1, 2, 3), 0.62),
                "b": Item("b", "battery", self.world, (1, 2, 3), 0),
                "c": Item("c", "card", self.world, (1, 2, 3)),
            }
        )

    def test_product_data(self):
        for bad in (-1, float("inf"), True, "2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Product("id", "Name", "Details", "Category", None, 1, 1, 1, bad, True)
        self.assertIsNone(self.card.width_m)
        self.assertIsNone(self.battery.mass_kg)

    def test_transfers_preserve_identity_and_scope(self):
        registry = self.registry
        for key in ("a", "b"):
            registry.transfer(key, self.hand)
            registry.transfer(key, self.main)
        self.assertEqual(registry.contents(self.main), ("a", "b"))
        registry.transfer("c", self.side)
        registry.transfer("b", self.second)
        self.assertEqual(registry.contents(self.main), ("a",))
        self.assertEqual(registry.contents(self.side), ("c",))
        self.assertEqual(registry.contents(self.second), ("b",))
        registry.transfer("a", self.hand)
        registry.transfer("a", self.bay)
        self.assertEqual(registry.contents(self.main), ())
        self.assertEqual(registry.contents(self.bay), ("a",))
        self.assertEqual(registry.instances["a"].state, 0.62)
        self.assertEqual(registry.instances["a"].identity, "a")
        self.assertEqual(registry.instances["a"].part_number, registry.instances["b"].part_number)

    def test_failed_transfers_are_atomic(self):
        registry = self.registry
        registry.transfer("a", self.hand)
        initial = registry.instances
        for key, destination in (
            ("b", self.hand),
            ("c", self.bay),
            ("a", Location(Slot.VEHICLE, "missing", "main")),
        ):
            with self.subTest(destination=destination), self.assertRaises(ValueError):
                registry.transfer(key, destination)
            self.assertIs(registry.instances, initial)

    def test_nested_locations_reject_cycles_and_unknown_parents(self):
        registry = self.registry
        a = Location(Slot.CONTAINED, "a", "inside")
        b = Location(Slot.CONTAINED, "b", "inside")
        missing = Location(Slot.CONTAINED, "missing", "inside")
        for loc in (a, b, missing):
            registry.containers[loc] = Container(loc, "Inside")
        registry.transfer("a", b)
        for key, destination in (("b", a), ("b", b), ("c", missing)):
            with self.subTest(key=key, destination=destination), self.assertRaises(ValueError):
                registry.transfer(key, destination)
        self.assertEqual(registry.contents(b), ("a",))
        self.assertEqual(registry.contents(self.world), ("b", "c"))
