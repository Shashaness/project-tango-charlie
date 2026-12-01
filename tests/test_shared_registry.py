"""Registry policies and deterministic network presentation tests."""

import json
import tempfile
import unittest
from pathlib import Path

from distributed.catalog import PROJECTION, load_catalog, manifests
from distributed.interpolation import MotionHistory
from distributed.protocol import ProtocolError
from distributed.replica import MotionPublisher, Replica, ServerClock
from distributed.world import Registry, initial_motion


class CatalogTests(unittest.TestCase):
    def test_canonical_fingerprint_ignores_path_format_order_and_cosmetics(self):
        descriptor, rows = load_catalog()
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            data = manifests()
            data["world"]["assets"]["hangar"]["path"] = "/client/other.glb"
            data["world"]["environment"]["terrain"]["directory"] = "/local/elevation/"
            data["objects"]["objects"]["computer"]["color"] = [1, 1, 1]
            for name, value in data.items():
                if isinstance(value, dict):
                    value = dict(reversed(list(value.items())))
                (directory / f"{name}.json").write_text(json.dumps(value, indent=4))
            compatible, same = load_catalog(directory, PROJECTION)
            self.assertEqual(descriptor, compatible)
            self.assertEqual(rows, same)
            data["world"]["entities"][0]["transform"]["position"][0] += 1
            (directory / "world.json").write_text(json.dumps(data["world"]))
            with self.assertRaisesRegex(ValueError, "stale"):
                load_catalog(directory, PROJECTION)

    def test_manifest_ids_containment_and_kinetic_classification(self):
        _, rows = load_catalog()
        self.assertEqual(rows["hangar_01"]["replication"], "manifest")
        self.assertEqual(rows["personnel_door"]["replication"], "on_change")
        self.assertEqual(rows["personnel_door"]["mobility"], "static")
        self.assertEqual(rows["battery_original"]["replication"], "derived")
        self.assertEqual(rows["battery_original"]["parent"], "trolley")
        self.assertEqual(rows["battery_a"]["parent"], "battery_station")
        self.assertEqual(rows["office_key"]["asset"], "hangar-b-access-card")
        self.assertEqual(rows["crane_station"]["capabilities"], ["inspect"])
        for identity in ("hangar-jeep", "trolley", "tc167"):
            self.assertEqual(rows[identity]["mobility"], "kinetic")
        self.assertEqual(Registry(rows).snapshot()[0], 0)


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.registry = Registry()
        self.registry.register("driver", "female_pilot", 0)
        self.registry.register("other", "female_pilot", 1)
        self.members = ("hangar-jeep", "trolley")

    def test_atomic_update_membership_and_dissolution(self):
        reg = self.registry
        assigned = reg.set_group("tow", self.members, "driver")
        self.assertEqual({row.revision for row in assigned}, {reg.revision})
        epoch = assigned[0].epoch
        before = reg.revision
        left = assigned[0].state | {"sequence": 1, "position": [10, 0, 10]}
        with self.assertRaises(ProtocolError):
            reg.update_group("driver", "tow", epoch, {"hangar-jeep": left})
        self.assertEqual(reg.revision, before)
        self.assertNotEqual(assigned[0].state, left)
        with self.assertRaises(ProtocolError):
            reg.update("driver", "hangar-jeep", left, epoch, "active")
        states = {key: reg.objects[key].state | {"sequence": 1} for key in self.members}
        states["hangar-jeep"] = left
        reg.update_group("driver", "tow", epoch, states)
        self.assertEqual(reg.objects["hangar-jeep"].state, left)

        new = reg.set_group("tow", ("hangar-jeep", "tc167"), "other")
        self.assertEqual({obj.epoch for obj in new}, {epoch + 1})
        self.assertIsNone(reg.objects["trolley"].authority)
        self.assertEqual(reg.objects["hangar-jeep"].state["position"], left["position"])
        self.assertEqual(reg.objects["hangar-jeep"].state["sequence"], 0)
        with self.assertRaises(ProtocolError):
            reg.update_group(
                "driver",
                "tow",
                epoch,
                {k: reg.objects[k].state | {"sequence": 1} for k in ("hangar-jeep", "tc167")},
            )
        reg.set_group("tow", ())
        self.assertNotIn("tow", reg.groups)
        self.assertIsNone(reg.objects["hangar-jeep"].group)

    def test_invalid_group_leaves_snapshot_identical_and_policy_rejects_motion(self):
        reg = self.registry
        reg.set_group("tow", self.members, "driver")
        before = reg.snapshot()
        for members, authority in (
            (("tc167", "trolley"), "other"),
            (("tc167", "hangar_01"), "other"),
            (("tc167", "missing"), "other"),
            (("tc167", "tc167"), "other"),
            (("tc167", "trolley"), "not-a-session"),
        ):
            with self.subTest(members=members), self.assertRaises(ProtocolError):
                reg.set_group("bad", members, authority)
            self.assertEqual(reg.snapshot(), before)
        for identity in ("hangar_01", "personnel_door", "battery_original"):
            with (
                self.subTest(identity=identity),
                self.assertRaisesRegex(ProtocolError, "continuously replicated"),
            ):
                reg.update("driver", identity, {}, 1, "active")


class PresentationTests(unittest.TestCase):
    def test_sleep_sends_final_pose_and_refresh_with_immediate_resume(self):
        motion = MotionPublisher(settle=0.35, refresh=1)
        still = initial_motion([1, 0, 0], [0, 0, 0, 1])
        self.assertEqual(motion.activity(still, 0), "active")
        self.assertEqual(motion.activity(still, 0.34), "active")
        self.assertEqual(motion.activity(still, 0.36), "sleeping")
        self.assertIsNone(motion.activity(still, 0.37))
        self.assertEqual(motion.activity(still, 1.37), "sleeping")
        moving = still | {"linear_velocity": [1, 0, 0]}
        self.assertEqual(motion.activity(moving, 1.38), "active")

    def test_interpolation_shortest_arc_bounds_and_discontinuities(self):
        history = MotionHistory(delay_ms=100, capacity=3)

        def row(stamp, x, revision, epoch=1, orientation=None):
            return {
                "revision": revision,
                "epoch": epoch,
                "time_ms": stamp,
                "state": initial_motion([x, 0, 0], orientation or [0, 0, 0, 1]),
            }

        history.append(row(100, 0, 1))
        history.append(row(200, 2, 2, orientation=[0, 0, 0, -1]))
        mid = history.sample(250)
        self.assertAlmostEqual(mid["position"][0], 1)
        self.assertAlmostEqual(abs(mid["orientation"][3]), 1)
        self.assertEqual(history.sample(3000)["position"][0], 2)
        history.append(row(195, 1, 1))
        self.assertEqual(len(history.samples), 2)
        history.append(row(210, 3, 3))
        history.append(row(225, 4, 4))
        self.assertEqual(len(history.samples), 3)
        history.append(row(230, 100, 5))
        self.assertEqual(len(history.samples), 1)
        self.assertEqual(history.sample(200)["position"][0], 100)
        history.append(row(240, 101, 6, epoch=2))
        self.assertEqual(len(history.samples), 1)
        history.append(row(220, 101.2, 7, epoch=2))
        self.assertEqual(len(history.samples), 1)

    def test_clock_epochs_are_independent_and_stale_replica_deltas_are_ignored(self):
        clock = ServerClock()
        clock.observe(5010, 5030, 1020)
        self.assertEqual(clock.estimate(5200, 0), 1200)
        clock.observe(5200, 5500, 1500)
        self.assertEqual(clock.estimate(5500, 0), 1500)
        reg = Registry()
        revision, objects = reg.snapshot()
        replica = Replica()
        replica.initialize({"revision": revision, "objects": objects})
        obj = reg.register("session", "female_pilot", 0)
        replica.apply({"type": "registered", "object": obj.wire()})
        old = replica.objects.copy()
        replica.apply({"type": "removed", "object_id": obj.identity, "revision": 0})
        self.assertEqual(replica.objects, old)
