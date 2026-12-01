"""Mechanical coupling, fixed-step towing and persistent recovery integration."""

import math
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from engine.jeep_asset import load_jeep
from engine.vehicle_asset import coupling_anchors, static_vehicle
from game.towing import CouplingState
from tests import test_recovery


class CouplingAssetTests(unittest.TestCase):
    def test_authored_anchors_and_hitch_hierarchy(self):
        jeep = load_jeep(decode_images=False)
        trolley, nodes = static_vehicle(
            Path("assets/models/vehicles/ATAT_773.glb"), decode_images=False
        )
        (tow,) = coupling_anchors(jeep).values()
        (receive,) = coupling_anchors(trolley).values()
        self.assertEqual((tow.interface, receive.interface), ("tow", "receive"))
        self.assertTrue(receive.requires_power)
        np.testing.assert_allclose(tow.matrix[:3, 3], (-0.00508499, 0, -3.14033437), atol=1e-8)
        np.testing.assert_allclose(receive.matrix[:3, 3], (0.15494584, 0, 1.0719254))
        anchor = next(n for n in jeep.nodes if n.extras.get("ptc_role") == "coupling")
        self.assertFalse(anchor.meshes)
        (hitch,) = anchor.children
        self.assertEqual(hitch.name, "hitch_mesh")
        self.assertTrue(hitch.meshes)
        self.assertFalse(nodes["magnetic"].meshes)
        hubs = [n for n in trolley.nodes if n.extras["ptc_role"] == "wheel_hub"]
        self.assertEqual(len(hubs), 4)
        self.assertTrue(
            all(not h.extras["ptc_driven"] and not h.extras["ptc_steers"] for h in hubs)
        )

    def test_multiple_anchors_and_invalid_metadata(self):
        from copy import copy

        from engine.gltf_loader import AssetError

        model = load_jeep(decode_images=False)
        first = next(n for n in model.nodes if n.extras.get("ptc_role") == "coupling")
        second = copy(first)
        second.extras = first.extras | {"ptc_id": "secondary"}
        model.nodes.append(second)
        self.assertEqual(set(coupling_anchors(model)), {"magnetic", "secondary"})
        for extras in (
            {"ptc_id": "magnetic"},
            {"ptc_capture_m": -1},
            {"ptc_interface": "sideways"},
            {"ptc_yaw_deg": 120},
        ):
            second.extras = first.extras | {"ptc_id": "secondary"} | extras
            with self.subTest(extras=extras), self.assertRaises(AssetError):
                coupling_anchors(model)


class TowingTests(unittest.TestCase):
    setUp = test_recovery.RecoveryTests.setUp
    load = test_recovery.RecoveryTests.load
    stand = test_recovery.RecoveryTests.stand
    park = test_recovery.RecoveryTests.park
    use = test_recovery.RecoveryTests.use

    @property
    def coupling(self):
        return self.scene.coupling

    def stage(self, distance=0.25, heading=0):
        c = self.coupling
        point = c.endpoints()[1][:3, 3]
        local = c.tow_anchor.matrix[:3, 3]
        self.park(point[0] - local[0], point[2] - local[2] + distance, 0)
        self.jeep.heading = heading

    def restore_power(self):
        self.stand(311, 4467)
        self.use("trolley_battery_bay", "REMOVE BATTERY")
        self.use("battery_original", "SET DOWN")
        self.scene._transfer("battery_a", self.scene.hand)
        self.assertIn("POWER RESTORED", self.use("trolley_battery_bay", "INSTALL BATTERY"))

    def settle(self, frames=450):
        for _ in range(frames):
            self.coupling.step(1 / 120, self.control.space)

    def latch(self):
        self.restore_power()
        self.stage()
        self.settle()
        self.assertIs(self.coupling.state, CouplingState.LATCHED)

    def test_capture_requires_power_distance_alignment_speed_and_clear_path(self):
        c = self.coupling
        self.stage()
        self.settle(1)
        self.assertIs(c.state, CouplingState.DISCONNECTED)
        self.restore_power()
        for distance, heading, speed in ((1, 0, 0), (0.25, math.pi, 0), (0.25, 0, -0.51)):
            self.stage(distance, heading)
            self.jeep.speed = speed
            self.settle(1)
            self.assertIs(c.state, CouplingState.DISCONNECTED)
        self.stage()
        self.jeep.speed = 0
        a, b = [m[:3, 3] for m in c.endpoints()]
        lo, hi = (a + b) / 2 - 0.1, (a + b) / 2 + 0.1
        wall = SimpleNamespace(boxes=lambda *args: [(lo, hi)])
        self.assertTrue(c.step(1 / 120, wall))
        self.assertIs(c.state, CouplingState.DISCONNECTED)

    def test_progressive_capture_cancellation_and_latch(self):
        c = self.coupling
        self.restore_power()
        self.stage()
        original = c.trailer.position.copy()
        self.settle(1)
        self.assertIs(c.state, CouplingState.ACQUIRING)
        self.assertFalse(c.trailer.brake)
        self.assertGreater(np.linalg.norm(c.trailer.position - original), 0)
        self.assertLess(np.linalg.norm(c.trailer.position - original), 0.01)
        self.jeep.position[2] += 2
        self.settle(1)
        self.assertIs(c.state, CouplingState.DISCONNECTED)
        self.assertTrue(c.trailer.brake)
        self.stage()
        self.settle()
        self.assertIs(c.state, CouplingState.LATCHED)
        original = c.trailer.position.copy()
        self.settle(60)
        np.testing.assert_allclose(c.trailer.position, original, atol=0.001)
        self.assertLess(c.max_separation, 0.002)

    def drive(self, throttle, steer=0, frames=45, brake=False):
        for _ in range(frames):
            self.jeep.update(1 / 120, self.control.space, throttle, steer, brake)

    def test_forward_turning_reverse_and_wheels(self):
        self.latch()
        c = self.coupling
        self.jeep.parking_brake = False
        prior = c.trailer.position.copy()
        wheel_spin = c.trailer.wheel_spin.copy()
        self.drive(0.5)
        self.assertGreater(c.trailer.position[2], prior[2])
        self.assertFalse(np.allclose(wheel_spin, c.trailer.wheel_spin))
        for steer in (-0.35, 0.35):
            prior = self.jeep.heading
            self.drive(0.5, steer, 60)
            self.assertNotEqual(self.jeep.heading, prior)
            self.assertNotAlmostEqual(self.jeep.heading, c.trailer.heading)
        self.assertIn("STOP", c.release())
        self.drive(0, brake=True, frames=240)
        self.assertEqual(self.jeep.speed, 0)
        prior = c.trailer.position.copy()
        self.drive(-0.35, 0.1, 65)
        self.assertLess(c.trailer.position[2], prior[2])
        self.assertTrue(c.trailer.contacts.all())
        self.assertGreater(np.ptp(c.trailer.wheel_spin), 0.001)
        self.assertLess(c.max_separation, 0.002)

    def test_articulation_limit_and_power_loss(self):
        self.latch()
        c = self.coupling
        self.scene._transfer("battery_a", self.scene.rack[0])
        self.assertFalse(self.scene.electrically_operational)
        self.settle(10)
        self.assertIs(c.state, CouplingState.LATCHED)
        old = c.trailer.position.copy()
        self.jeep.heading = math.radians(89)
        self.assertFalse(c.step(1 / 120, self.control.space))
        np.testing.assert_array_equal(c.trailer.position, old)

    def test_sloped_support_and_incompatible_interfaces(self):
        from dataclasses import replace

        from game.towing import MagneticCoupling

        c = self.coupling
        wrong = replace(c.receiver, technology="incompatible")
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            MagneticCoupling(self.jeep, c.trailer, c.tow_anchor, wrong, lambda: True)
        _, receive = c.endpoints()
        point = receive[:3, 3]
        ground = SimpleNamespace(
            height=lambda at: 0.08 * (at[0] - point[0]) + 0.03 * (at[2] - point[2])
        )
        space = SimpleNamespace(ground=ground)
        pose = c.trailer.fit(point, c.receiver, 0, space, c.limits)
        self.assertIsNotNone(pose)
        self.assertGreater(abs(pose[3]), 0.05)
        c.trailer.apply(pose, 1 / 120)
        self.assertTrue(c.trailer.contacts.all())
        np.testing.assert_allclose(c.trailer.anchor(c.receiver)[:3, 3], point, atol=1e-10)

    def test_save_resume_release_and_rearm(self):
        self.latch()
        before = self.coupling.snapshot()
        self.c.save(self.game)
        self.load()
        self.assertEqual(self.coupling.snapshot(), before)
        point = self.coupling.endpoints()[0][:3, 3]
        self.stand(point[0] + 0.85, point[2])
        self.assertIn("DISCONNECTED", self.use("disconnect_coupling", "DISCONNECT COUPLING"))
        self.settle(15)
        self.assertTrue(self.coupling.inhibited)
        self.assertTrue(self.coupling.trailer.brake)
        self.c.save(self.game)
        self.load()
        self.assertIs(self.coupling.state, CouplingState.DISCONNECTED)
        self.assertTrue(self.coupling.inhibited)
        self.jeep.position[2] += 2
        self.settle(1)
        self.assertFalse(self.coupling.inhibited)
        self.stage()
        self.settle()
        self.assertIs(self.coupling.state, CouplingState.LATCHED)

    def test_schema_five_defaults_and_mid_capture_save(self):
        import json

        raw = json.loads(self.path.read_text())
        raw["schema_version"] = 5
        raw.pop("towing")
        self.path.write_text(json.dumps(raw))
        self.load()
        self.assertIs(self.coupling.state, CouplingState.DISCONNECTED)
        self.assertTrue(self.coupling.trailer.brake)
        self.restore_power()
        self.stage()
        self.settle(30)
        before = self.coupling.trailer.position.copy()
        self.assertIs(self.coupling.state, CouplingState.ACQUIRING)
        self.c.save(self.game)
        self.load()
        self.assertIs(self.coupling.state, CouplingState.DISCONNECTED)
        np.testing.assert_array_equal(self.coupling.trailer.position, before)
        self.assertTrue(self.scene.electrically_operational)

    def open_test_area(self):
        from engine.game import Game
        from game.arrival import open_campaign

        self.c = open_campaign(self.path, new=True)
        self.game = Game(campaign=self.c)
        self.addCleanup(self.game.world.terrain.dataset.close)
        self.control = self.game.player_control
        self.scene = self.c.objects
        self.jeep = self.coupling.driver
        self.pilot = self.control._pilot
        self.cmd = self.game.input

    def latch_in_test_area(self):
        from game.equipment import Location, Slot

        self.open_test_area()
        self.scene._transfer("battery_original", self.scene.hand)
        self.scene._transfer("battery_original", Location(Slot.WORLD), position=(340, 0.305, 4440))
        self.scene._transfer("battery_a", self.scene.trolley_bay)
        self.stage()
        self.settle()
        self.assertIs(self.coupling.state, CouplingState.LATCHED)
        self.jeep.parking_brake = False

    def test_test_placement_and_scaled_proxy_and_battery_follow_pose(self):
        self.open_test_area()
        c = self.coupling
        trailer = c.trailer
        np.testing.assert_allclose(np.mean(trailer.bounds(), axis=0)[[0, 2]], (383, 4480))
        (path, model_matrix, sdk), = self.scene.visual_rows()
        self.assertEqual(path.name, "ATAT_773.glb")
        self.assertTrue(sdk and self.scene.visible(self.scene.objects["trolley"]))
        self.assertEqual(trailer.identity, "trolley")
        self.assertEqual(trailer.heading, 0)
        np.testing.assert_allclose(model_matrix[:3, :3], np.eye(3) * 5)
        self.assertAlmostEqual(np.ptp(np.array(trailer.bounds())[:, 2]), 9.37570995, places=5)
        self.assertEqual(len(trailer.collision_boxes()), 6)
        for heading, pitch, roll in [(0, 0, 0), (0.75, -0.1, 0.13), (1.6, 0.15, -0.1)]:
            trailer.heading, trailer.pitch, trailer.roll = heading, pitch, roll
            model = trailer.model_matrix()
            for box, (lo, hi, transform) in zip(
                trailer.collision_boxes(), trailer.proxies, strict=True
            ):
                expected = model @ transform @ (*((lo + hi) / 2), 1)
                np.testing.assert_allclose(box.center, expected[:3])
                np.testing.assert_allclose(box.half, (hi - lo) * 2.5)
            battery = self.scene.transform("battery_original")
            np.testing.assert_allclose(
                np.linalg.solve(model, (*battery[:3, 3], 1))[:3],
                (-0.06, -0.06, -0.48),
            )
            np.testing.assert_allclose(battery[:3, :3].T @ battery[:3, :3], np.eye(3), atol=1e-10)
        self.c.save(self.game)
        self.load()
        np.testing.assert_allclose(self.scene.transform("battery_original"), battery)

    def install_test_obstacle(self, lo, hi):
        space = self.control.space
        real = self.scene.named_obstacles

        def named(lower, upper):
            yield from real(lower, upper)
            yield "test obstacle", lo, hi

        space.interactive_obstacles = named

    def test_obstacle_denies_forward_and_reverse_escape_survives_resume(self):
        self.latch_in_test_area()
        c = self.coupling
        nose = c.trailer.bounds()[1]
        lo = np.array((nose[0] - 1.9, 0.25, nose[2] + 0.03))
        hi = np.array((nose[0] + 0.3, 0.70, nose[2] + 0.27))
        # Keep the wall's top below the visual hitch and ahead of the trolley's socket.
        self.install_test_obstacle(lo, hi)
        self.drive(0.65, frames=120)
        rejection = self.jeep.rejection or c.rejection
        self.assertEqual(rejection[:2], ("obstacle", "test obstacle"))
        # Put the obstacle across the stopped pose to exercise actual initial penetration.
        lo[2] -= 0.12
        c.trailer.stop()
        self.c.save(self.game)
        self.load()
        self.jeep.parking_brake = False
        self.install_test_obstacle(lo, hi)
        self.assertIs(self.coupling.state, CouplingState.LATCHED)
        position = self.jeep.position.copy()
        self.drive(0.5, frames=12)
        np.testing.assert_array_equal(self.jeep.position, position)
        self.drive(-0.5, frames=90)
        self.assertLess(self.jeep.position[2], position[2] - 0.25)
        self.assertIs(self.coupling.state, CouplingState.LATCHED)

    def test_forward_escape_from_reverse_obstruction_and_stationary_release(self):
        self.latch_in_test_area()
        c = self.coupling
        rear = c.trailer.bounds()[0]
        lo = rear + (-0.1, 0, -0.4)
        hi = rear + (3.75, 1.3, 0.10)
        self.install_test_obstacle(lo, hi)
        position = self.jeep.position.copy()
        self.drive(-0.5, frames=30)
        np.testing.assert_array_equal(self.jeep.position, position)
        self.assertEqual(c.rejection[:2], ("obstacle", "test obstacle"))
        door = self.jeep.anchor("Exit.L")
        self.stand(door[0], door[2])
        self.assertTrue(self.control.interact(), self.control.message)
        self.cmd.coupling_release_pressed = True
        self.game.update(0)
        self.assertIs(c.state, CouplingState.DISCONNECTED)
        self.cmd.coupling_release_pressed = False
        self.latch_in_test_area()
        self.install_test_obstacle(lo, hi)
        position = self.jeep.position.copy()
        self.drive(0.55, frames=90)
        self.assertGreater(self.jeep.position[2], position[2] + 0.25)
        self.assertIs(self.coupling.state, CouplingState.LATCHED)

    def test_articulation_violation_can_recover_while_latched(self):
        self.latch_in_test_area()
        c = self.coupling
        space = self.control.space
        target = c.endpoints()[0][:3, 3]
        pose = c.trailer.fit(target, c.receiver, math.radians(87), space)
        c.trailer.apply(pose, 1 / 120)
        c.trailer.stop()
        self.drive(-0.5, frames=5)
        self.assertEqual(c.rejection[0], "yaw")
        self.drive(0.7, frames=120)
        self.assertLess(abs(c.trailer.heading), c.limits["yaw_deg"])
        self.assertLess(np.linalg.norm(c.endpoints()[0][:3, 3] - c.endpoints()[1][:3, 3]), 0.001)

    def test_mutual_contact_rejects_body_overlap_with_coupling_enabled(self):
        self.latch_in_test_area()
        c = self.coupling
        jeep = self.jeep
        driver = jeep.position.copy(), jeep.heading, jeep.pitch, jeep.roll
        trailer = c.trailer.position.copy(), c.trailer.heading, c.trailer.pitch, c.trailer.roll
        proposed = driver[0] - jeep.forward * 2, *driver[1:]
        self.assertFalse(
            c._check_contact(
                self.control.space, driver, proposed, trailer, trailer, check_static=False
            )
        )
        self.assertIs(c.state, CouplingState.LATCHED)
        self.assertEqual(c.rejection[:2], ("vehicle contact", jeep.identity))

    def test_debug_overlay_leaves_simulation_state_independent(self):
        from engine.collision_debug import CollisionDebug

        self.latch_in_test_area()
        initial = self.c.payload(self.game)
        overlay = CollisionDebug()
        self.assertFalse(overlay.enabled)
        overlay.enabled = True
        self.assertGreater(
            len(overlay.vertices(self.control.space, (self.jeep,), self.scene, self.jeep.position)),
            100,
        )
        self.assertEqual(self.c.payload(self.game), initial)
