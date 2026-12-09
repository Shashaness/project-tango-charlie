"""SPA1 geometry and authenticated frame transition coverage."""

import asyncio
import math
import unittest

import test_autonomous_interior as fixtures

from distributed.catalog import load_catalog
from distributed.interior import load_configuration
from distributed.interpolation import MotionHistory
from distributed.protocol import ProtocolError, encode, message
from game.building_definitions import BOBS_OVEN, BUILDINGS
from game.spatial import (
    REGIONAL,
    EntityPose,
    Frame,
    FrameRegistry,
    RigidTransform,
    arrival_frames,
    room_frame,
    yaw,
)


class FrameTests(unittest.TestCase):
    def setUp(self):
        self.root = Frame("root", "world", None, "test", representation="namespace")
        self.region = Frame("region", "world", "root", "test")

    def test_nested_pose_and_vector_round_trip(self):
        turn = RigidTransform((10, 0, 0), yaw(math.pi / 2))
        frames = FrameRegistry(
            [
                self.root,
                self.region,
                Frame("a", "world", "region", "test", turn),
                Frame("b", "world", "a", "test", RigidTransform((0, 0, 2))),
            ]
        )
        pose = EntityPose(
            "pilot", "b", (0, 0, 1), linear_velocity_mps=(0, 0, 3), angular_velocity_radps=(0, 2, 0)
        )
        parent = frames.reexpress(pose, "region")
        for actual, expected in zip(parent.position_m, (13, 0, 0)):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(parent.orientation_xyzw, yaw(math.pi / 2)):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(parent.linear_velocity_mps, (3, 0, 0)):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(parent.angular_velocity_radps, (0, 2, 0))
        self.assertAlmostEqual(frames.transform("b", "region").direction((0, 0, 1))[0], 1)
        restored = frames.reexpress(parent, "b")
        for name in ("position_m", "orientation_xyzw", "linear_velocity_mps"):
            for actual, expected in zip(getattr(restored, name), getattr(pose, name)):
                self.assertAlmostEqual(actual, expected)
        self.assertEqual(EntityPose(**pose.record()), pose)

    def test_rejects_invalid_registry_and_pose(self):
        frames = FrameRegistry([self.root, self.region])
        wrong = (
            [self.root, self.root],
            [self.root, Frame("a", "world", "missing", "test")],
            [self.root, Frame("a", "world", "b", "test"), Frame("b", "world", "a", "test")],
            [self.root, self.region, Frame("a", "other", "region", "test", RigidTransform())],
            [self.root, self.region, Frame("a", "world", "region", "test")],
            [
                Frame(f"f{i}", "world", f"f{i - 1}" if i else "root", "test", RigidTransform())
                for i in range(17)
            ]
            + [self.root],
        )
        for definitions in wrong:
            with self.subTest(definitions=definitions), self.assertRaises(ValueError):
                FrameRegistry(definitions)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            frames.validate_pose(EntityPose("pilot", "missing", (0, 0, 0)))
        with self.assertRaisesRegex(ValueError, "namespace"):
            frames.transform("root", "region")
        owned = FrameRegistry(
            [
                self.root,
                self.region,
                Frame(
                    "body",
                    "world",
                    "region",
                    "test",
                    classification="moving",
                    associated_entity="pilot",
                ),
            ]
        )
        with self.assertRaisesRegex(ValueError, "owns"):
            owned.validate_pose(EntityPose("pilot", "body", (0, 0, 0)))
        with self.assertRaises(ValueError):
            RigidTransform((float("nan"), 0, 0))
        with self.assertRaises(ValueError):
            RigidTransform(rotation=(0, 0, 0, 2))

    def test_arrival_portal_and_driver_anchor_parity(self):
        _, catalog = load_catalog()
        projection, _ = load_configuration()
        registry = arrival_frames(BUILDINGS, projection, catalog)
        building = room_frame(BOBS_OVEN.identity, projection["zone"])
        door = registry.transform(building, REGIONAL).position(projection["door"])
        for actual, expected in zip(door, BOBS_OVEN.door_center):
            self.assertAlmostEqual(actual, expected, places=5)
        vehicle = "arrival:hangar-jeep"
        seat = registry.transform(f"{vehicle}:driver", vehicle)
        station = catalog["hangar-jeep"]["stations"][0]
        self.assertEqual(seat.translation, tuple(station["position"]))
        for actual, expected in zip(seat.rotation, station["orientation"]):
            self.assertAlmostEqual(actual, expected)
        with self.assertRaisesRegex(ValueError, "moving"):
            registry.transform(f"{vehicle}:driver", REGIONAL)

    def test_interpolation_fences_frame_and_epoch(self):
        history = MotionHistory()
        row = dict(
            frame_id=REGIONAL, epoch=1, revision=20, time_ms=200, state=dict(position=[0, 0, 0])
        )
        history.append(row)
        history.append(row | dict(frame_id="room", revision=21))
        self.assertEqual(history.samples[-1]["frame_id"], REGIONAL)
        history.append(row | dict(frame_id="room", epoch=2, revision=1, time_ms=210))
        history.append(row | dict(revision=22, time_ms=220))
        self.assertEqual(len(history.samples), 1)
        self.assertEqual(history.samples[0]["frame_id"], "room")


class SpatialNetworkTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AutonomousNetworkTests.asyncSetUp
    wait_for = fixtures.AutonomousNetworkTests.wait_for
    client = fixtures.AutonomousNetworkTests.client
    enter = fixtures.AutonomousNetworkTests.enter

    async def test_canonical_frame_and_scope_at_portal(self):
        world = self.fixture.server
        kara, bob, observer = (
            self.client(self.fixture.first),
            self.client(self.creds, "baker_bob"),
            self.client(self.fixture.second),
        )
        for peer in (kara, bob, observer):
            await asyncio.to_thread(peer.open)
        first = world.entity_pose(kara.avatar)
        self.assertEqual(first.frame_id, REGIONAL)
        await self.enter(kara)
        current = world.entity_pose(kara.avatar)
        self.assertEqual(current.frame_id, world.interior.frame_id)
        self.assertEqual(current.authority_epoch, first.authority_epoch + 1)
        self.assertIsNone(world.registry.objects[kara.avatar].regional_pose())
        self.assertEqual(current.position_m[::2], world.interior.navigation.entry)
        self.assertIsNone(observer.interior_snapshot())
        self.assertEqual(world.entity_pose(bob.avatar).frame_id, current.frame_id)
        raw_binding = kara.interior_binding
        for field, value, code in (
            ("frame_id", REGIONAL, "interior_scope"),
            ("epoch", first.authority_epoch, "obsolete_epoch"),
        ):
            command = {
                k: raw_binding[k]
                for k in (
                    "world_instance",
                    "building",
                    "zone",
                    "frame_id",
                    "epoch",
                    "grant",
                )
            }
            command[field] = value
            frame = message(
                "interior_input",
                request=100,
                control_generation=1,
                first_step=1,
                inputs=[[1, 0, 0]],
                **command,
            )
            self.assertTrue(encode(frame))
            with self.assertRaises(ProtocolError) as rejected:
                world.interior_command(world.peers[kara.session], frame)
            self.assertEqual(rejected.exception.code, code)
        with self.assertRaisesRegex(ProtocolError, "Unknown indoor frame"):
            kara._accept(raw_binding | {"frame_id": REGIONAL})
        self.assertTrue(kara.request_building(BOBS_OVEN.identity, False))
        self.assertTrue((await self.wait_for(kara.take_building_outcome))["accepted"])
        self.assertIsNone(kara.interior_snapshot())
        final = world.entity_pose(kara.avatar)
        self.assertEqual(final.frame_id, REGIONAL)
        self.assertEqual(final.position_m, BOBS_OVEN.exit_position)
        self.assertEqual(final.authority_epoch, current.authority_epoch + 1)
        await asyncio.to_thread(bob.close)
        await self.wait_for(lambda: world.interior.actors[bob.avatar].session is None)
        self.assertEqual(world.entity_pose(bob.avatar).frame_id, current.frame_id)
