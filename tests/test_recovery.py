"""Q1.3A state, contextual actions, and expanded save compatibility."""

import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from engine.game import Game
from game.arrival import ExpandedArrival, open_campaign
from game.equipment import Battery, Condition, Slot
from game.player_control import ControlMode
from game.quests.manager import Status


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "recovery.json"
        self.load()

    def load(self):
        self.c = open_campaign(self.path) if self.path.exists() else ExpandedArrival(self.path)
        self.game = Game(campaign=self.c)
        self.addCleanup(self.game.world.terrain.dataset.close)
        self.control = self.game.player_control
        self.scene = self.c.objects
        self.jeep = self.game.world.ground_vehicles[0]
        self.pilot = self.control._pilot
        self.cmd = self.game.input

    def stand(self, x, z, heading=(-1, 0, 0)):
        self.pilot.position[:] = (x, 0, z)
        self.pilot.forward[:] = heading
        self.game.update(0)

    def use(self, key, action, *, inspect=False):
        obj = next(
            o for o in self.scene.candidates(self.pilot, self.control.space) if o.identity == key
        )
        self.assertTrue(
            self.scene.in_reach(obj, self.pilot, self.control.space),
            (key, self.pilot.position, self.scene._point(obj)),
        )
        self.assertEqual(self.scene.action(obj), action)
        self.c._selected_id = key
        self.cmd.pilot_run = inspect
        self.cmd.inspect_pressed = True
        self.game.update(0.01)
        self.cmd.inspect_pressed = self.cmd.pilot_run = False
        return self.c.notice_detail

    def park(self, x, z, heading):
        self.jeep.position[:] = (x, 0, z)
        self.jeep.heading = heading
        self.jeep.place(self.game.world.ground)

    def test_sdk_trolley_visual_collision_and_legacy_ids(self):
        from engine.vehicle_asset import static_vehicle, static_vehicle_geometry

        ((path, matrix, sdk),) = self.scene.visual_rows()
        self.assertTrue(sdk)
        self.assertEqual(path.name, "trolly_ATAT_773.glb")
        _, components = static_vehicle(path, decode_images=False)
        hubs = [node for node in components.values() if node.extras["ptc_role"] == "wheel_hub"]
        self.assertEqual(len(hubs), 4)
        self.assertFalse(any(node.extras["ptc_driven"] for node in hubs))
        np.testing.assert_allclose(matrix[:3, :3], np.eye(3) * 5)
        _, contact, _ = static_vehicle_geometry(path)
        self.assertAlmostEqual((matrix @ (0, contact, 0, 1))[1], 0)
        trolley = self.scene.objects["trolley"]
        low, high = self.scene._bounds(trolley)
        np.testing.assert_allclose(((low + high) / 2)[[0, 2]], (315, 4470))
        self.assertFalse(self.scene.draw_box(trolley))
        self.assertGreater(high[1], 1.7)
        self.assertLess(low[1], 0)
        self.assertGreater(low[1], -0.06)
        np.testing.assert_allclose(
            self.scene.anchors["tow_connection"], self.scene.coupling.endpoints()[1][:3, 3]
        )
        hits = self.scene.obstacles(low, high)
        for proxy in self.scene.towable.collision_boxes():
            self.assertTrue(any(np.allclose(box, proxy.bounds()) for box in hits))
        for key in self.scene.snapshot():
            if key.startswith(("trolley_wheel_", "trolley_support_")):
                self.assertFalse(self.scene.visible(self.scene.objects[key]))
        self.stand(311, 4467)
        self.assertTrue(
            self.scene.in_reach(
                self.scene.objects["trolley_battery_bay"], self.pilot, self.control.space
            )
        )

    def test_condition_and_charge_are_independent(self):
        original = self.scene.batteries["battery_original"]
        self.assertIs(original.condition, Condition.SERVICEABLE)
        self.assertEqual(original.charge, 0)
        self.assertFalse(self.scene.compatible("battery_original"))
        self.assertTrue(self.scene.compatible("battery_a"))
        self.assertFalse(self.scene.compatible("battery_b"))
        for condition in (Condition.FAILED, Condition.DETERIORATED, Condition.UNKNOWN):
            self.assertFalse(
                Battery(original.interface, condition, 1).supplies(original.interface, 0.25)
            )
        self.assertFalse(
            Battery("different", Condition.SERVICEABLE, 1).supplies(original.interface, 0.25)
        )
        self.assertTrue(self.scene.readiness["towable"])
        self.assertFalse(self.scene.electrically_operational)
        self.assertFalse(self.scene.readiness["ready_for_loaded_transport"])

    def test_handle_load_deliver_remove_install_and_resume(self):
        wreck = self.game.player_vehicle.position.copy()
        self.stand(312, 4470)
        self.assertIn("DEPLETED", self.use("trolley", "INSPECT"))
        self.assertIn("battery_fault", self.c.facts)
        self.park(302, 4596, math.pi)
        self.stand(303.25, 4598.55)
        self.use("battery_station", "INSPECT")
        self.assertIn("SERVICEABLE", self.use("battery_a", "LIFT", inspect=True))
        self.assertIn("battery_eligible", self.c.facts)
        self.assertNotIn("batteries_exam", self.c.facts)
        self.stand(307.35, 4598.1)
        self.assertIn("DETERIORATED", self.use("battery_b", "LIFT", inspect=True))
        self.assertIn("batteries_exam", self.c.facts)
        self.stand(303.25, 4598.55)
        self.use("battery_a", "LIFT")
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.CARRIED)
        self.assertEqual(self.scene.movement_scale, 0.5)
        self.assertNotIn("battery_a", self.scene.inventory(self.c.owner))
        self.stand(302, 4599.45)
        self.jeep.speed = 1
        self.assertIn("STOP THE VEHICLE", self.use("jeep_cargo_bay", "STORE CARRIED ITEM"))
        self.jeep.speed = 0
        self.use("jeep_cargo_bay", "STORE CARRIED ITEM")
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.VEHICLE)
        offset = self.scene.items.containers[self.scene.cargo["battery_a"].location].volume[:3, 3]
        np.testing.assert_allclose(
            self.scene.transform("battery_a")[:3, 3], (self.jeep.model_matrix() @ (*offset, 1))[:3]
        )
        self.c.save(self.game)
        self.load()
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.VEHICLE)
        self.assertEqual(self.scene.cargo["battery_a"].transport_m, 0)
        self.assertNotIn("battery_delivered", self.c.facts)
        self.park(306.5, 4498, math.pi)
        door = self.jeep.anchor("Exit.L")
        self.stand(door[0], door[2])
        self.assertTrue(self.control.interact(), self.control.message)
        self.assertIs(self.control.mode, ControlMode.GROUND_VEHICLE)
        self.jeep.parking_brake = False
        self.cmd.pilot_advance = 1
        for _ in range(180):
            self.game.update(1 / 30)
            if "battery_delivered" in self.c.facts:
                break
        self.assertIn("battery_delivered", self.c.facts)
        self.cmd.pilot_advance = 0
        self.cmd.fire_gun = True
        for _ in range(80):
            self.game.update(1 / 30)
        self.cmd.fire_gun = False
        self.assertTrue(self.control.interact(), self.control.message)
        self.park(306.5, 4472, 0)
        self.stand(311, 4467)
        self.use("trolley_battery_bay", "REMOVE BATTERY")
        self.assertIs(self.scene.cargo["battery_original"].slot, Slot.CARRIED)
        self.use("battery_original", "SET DOWN")
        position = self.scene.transform("battery_original")[:3, 3].copy()
        self.stand(306.5, 4468.65)
        self.use("jeep_cargo_bay", "ACCESS CARGO")
        self.use("cargo-item:battery_a", "RETRIEVE ITEM")
        self.stand(311, 4467.3)
        self.assertIn("POWER RESTORED", self.use("trolley_battery_bay", "INSTALL BATTERY"))
        self.assertTrue(self.scene.electrically_operational)
        self.assertFalse(self.scene.readiness["stabilized"])
        self.stand(312.35, 4474.1)
        self.assertIn("ONLINE", self.use("trolley", "INSPECT"))
        self.assertIn("trolley_online", self.c.facts)
        self.assertNotEqual(self.c.manager.status["Q002"], Status.COMPLETED)
        self.c.save(self.game)
        self.load()
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.INSTALLED)
        self.assertIs(self.scene.cargo["battery_original"].slot, Slot.WORLD)
        self.assertIn("battery_delivered", self.c.facts)
        self.assertIn("trolley_online", self.c.facts)
        self.assertTrue(self.scene.electrically_operational)
        np.testing.assert_array_equal(self.scene.transform("battery_original")[:3, 3], position)
        np.testing.assert_array_equal(self.game.player_vehicle.position, wreck)

    def test_browse_multiple_batteries_and_return_depleted(self):
        self.park(306.5, 4472, 0)
        self.stand(306, 4468.8)
        self.assertIn("EMPTY", self.use("jeep_cargo_bay", "ACCESS CARGO"))
        self.stand(311, 4467)
        self.use("trolley_battery_bay", "REMOVE BATTERY")
        self.stand(306.9, 4468.9)
        self.use("jeep_cargo_bay", "STORE CARRIED ITEM")
        self.assertFalse(self.scene.electrically_operational)
        self.assertFalse(self.scene.visible(self.scene.objects["battery_original"]))

        self.park(306.5, 4498, 0)
        door = self.jeep.anchor("Exit.L")
        self.stand(door[0], door[2])
        self.assertTrue(self.control.interact(), self.control.message)
        self.jeep.parking_brake = False
        self.cmd.pilot_advance = 1
        for _ in range(120):
            self.game.update(1 / 30)
        self.assertGreater(self.scene.cargo["battery_original"].transport_m, 5)
        self.cmd.pilot_advance = 0
        self.cmd.fire_gun = True
        for _ in range(80):
            self.game.update(1 / 30)
        self.cmd.fire_gun = False
        self.assertTrue(self.control.interact(), self.control.message)
        self.park(306, 4596.75, math.pi)
        self.stand(307.35, 4598.1)
        self.use("battery_b", "LIFT")
        self.stand(306, 4599.9)
        self.use("jeep_cargo_bay", "STORE CARRIED ITEM")
        compartment = self.scene.cargo_targets["jeep_cargo_bay"]
        self.assertCountEqual(
            self.scene.items.contents(compartment), ("battery_original", "battery_b")
        )
        self.c.save(self.game)
        self.load()
        self.assertCountEqual(
            self.scene.items.contents(compartment), ("battery_original", "battery_b")
        )
        self.assertEqual(self.scene.batteries["battery_b"].charge, 0.13)
        self.use("jeep_cargo_bay", "ACCESS CARGO")
        self.game.update(0)
        self.assertEqual(self.c.selection.identity, "cargo-item:battery_b")
        self.assertTrue(any("13% CHARGE" in line for line in self.c.hud_lines()))
        self.cmd.object_next_pressed = True
        self.game.update(0)
        self.cmd.object_next_pressed = False
        self.assertEqual(self.c.selection.identity, "cargo-item:battery_original")
        self.assertTrue(any("DEPLETED" in line for line in self.c.hud_lines()))
        self.cmd.inspect_pressed = True
        self.game.update(0.01)
        self.cmd.inspect_pressed = False
        self.assertEqual(self.scene.items.contents(self.scene.hand), ("battery_original",))
        self.stand(306, 4599.1)
        self.assertIn("RETURNED", self.use("battery_station", "RETURN BATTERY"))
        self.assertIs(self.scene.cargo["battery_original"].slot, Slot.RACK)
        self.assertEqual(self.scene.batteries["battery_original"].charge, 0)
        self.assertEqual(self.scene.items.contents(compartment), ("battery_b",))

    def test_schema_four_maps_legacy_cargo_and_inventory(self):
        self.stand(185.4, 4269.8)
        self.use("crane_access_card", "COLLECT")
        raw = json.loads(self.path.read_text())
        raw["schema_version"] = 4
        raw.pop("towing")
        raw["objects"]["jeep_cargo_bay"] = [0, 0, False, None, 0]
        raw["objects"]["crane_access_card"][3] = self.c.owner
        raw["cargo"]["items"] = {
            key: {
                "slot": "vehicle" if key == "battery_a" else item["location"][0],
                "position": item["position"],
                "transport_m": 25 if key == "battery_a" else 0,
                **item["state"],
            }
            for key, item in raw["cargo"]["items"].items()
            if item["state"] is not None
        }
        self.path.write_text(json.dumps(raw))
        self.load()
        compartment = self.scene.cargo_targets["jeep_cargo_bay"]
        self.assertEqual(self.scene.items.contents(compartment), ("battery_a",))
        self.assertEqual(self.scene.batteries["battery_a"].charge, 0.62)
        self.assertEqual(self.scene.cargo["battery_a"].transport_m, 25)
        self.assertIn("crane_access_card", self.scene.inventory(self.c.owner))
        self.assertIn("crane_card_taken", self.c.facts)
        self.c.save(self.game)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["schema_version"], 6)
        self.assertIsNone(saved["objects"]["crane_access_card"][3])

    def test_invalid_install_and_exclusive_slots(self):
        self.stand(311, 4467)
        self.use("trolley_battery_bay", "REMOVE BATTERY")
        self.assertIn("COMPATIBLE", self.use("trolley_battery_bay", "INSTALL BATTERY"))
        self.assertFalse(self.scene.electrically_operational)
        raw = self.scene.cargo_snapshot()
        raw["items"]["battery_a"]["location"] = ["carried", self.c.owner, None]
        with self.assertRaisesRegex(ValueError, "Duplicate cargo"):
            self.scene.restore_cargo(raw)
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.RACK)
        self.assertIs(self.scene.cargo["battery_original"].slot, Slot.CARRIED)

    def test_card_scopes_early_collection_and_sandbox(self):
        self.assertFalse(self.scene.credentials["office_key"].permits("vehicles", "crn-329"))
        self.stand(185.4, 4269.8)
        self.assertIn("crane_card_seen", self.c.facts)
        self.use("crane_access_card", "COLLECT")
        self.assertTrue(self.scene.authorized(self.c.owner, "vehicles", "crn-329"))
        self.assertFalse(self.scene.authorized(self.c.owner, "facilities", "hangar_b"))
        self.assertNotEqual(self.c.manager.status["Q002"], Status.COMPLETED)
        self.load()
        self.assertIn("crane_card_seen", self.c.facts)
        self.assertIn("crane_access_card", self.scene.inventory(self.c.owner))
        self.assertFalse(self.scene.visible(self.scene.objects["crane_access_card"]))
        self.assertEqual(
            sum("I found an access card near" in x for x in self.c._journal_entries()), 1
        )
        sandbox = Game(enemy_count=0)
        self.addCleanup(sandbox.world.terrain.dataset.close)
        self.assertNotIn("hangar_c", sandbox.world.scene.instances)
        self.assertIs(sandbox.player_control.mode, ControlMode.AIRCRAFT)

    def test_schema_three_adds_new_entities_without_moving_actors(self):
        raw = json.loads(self.path.read_text())
        raw["schema_version"] = 3
        raw.pop("towing")
        raw.pop("cargo")
        raw["objects"] = {
            k: v for k, v in raw["objects"].items() if k in self.scene.legacy_object_ids
        }
        removed = {
            "battery_fault",
            "visit_c",
            "station_found",
            "batteries_exam",
            "battery_eligible",
            "jeep_service",
            "battery_loaded",
            "battery_delivered",
            "battery_removed",
            "battery_installed",
            "trolley_online",
        }
        raw["quests"]["progress"]["Q002"] = {
            k: v for k, v in raw["quests"]["progress"]["Q002"].items() if k not in removed
        }
        raw["pilot"]["position"][0] += 2
        self.path.write_text(json.dumps(raw))
        self.load()
        np.testing.assert_array_equal(self.pilot.position, raw["pilot"]["position"])
        np.testing.assert_array_equal(
            self.jeep.position, raw["jeeps"][self.jeep.identity]["position"]
        )
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.RACK)
        self.c.save(self.game)
        self.assertEqual(json.loads(self.path.read_text())["schema_version"], 6)

    def test_handling_budget_sets_down_cargo(self):
        self.stand(303.25, 4598.55)
        self.use("battery_a", "LIFT")
        self.c.save(self.game)
        self.load()
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.CARRIED)
        self.stand(294, 4598.55)
        self.assertIs(self.scene.cargo["battery_a"].slot, Slot.WORLD)
        self.assertEqual(self.scene.movement_scale, 1)
        self.assertIn("USE THE JEEP", self.c.notice_detail)
        self.assertTrue(self.scene.solid(self.scene.objects["battery_a"]))
