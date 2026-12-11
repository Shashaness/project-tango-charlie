"""Canonical indoor locomotion, scoped connection state, and autonomous lifecycle."""

import asyncio
import math
import sys
import time
import unittest

import test_lifecycle as lifecycle

from distributed.access import AccessStore
from distributed.autonomous import AutonomousRuntime, Intention, Observation, WorkstationRounds
from distributed.checkpoints import Checkpoints
from distributed.connection import Connection
from distributed.interior import INTERVAL, Interior, load_configuration
from distributed.protocol import ProtocolError, encode, message, read_frame
from distributed.server import WorldServer
from distributed.tls import RuntimeTLS
from game.building_definitions import BOBS_OVEN


class ExecutiveTests(unittest.TestCase):
    def setUp(self):
        self.room = Interior(*load_configuration())
        self.config = self.room.configs["baker_bob"]
        self.actor = self.room.admit_actor(
            self.config["character_id"], "baker_bob", "peer", "grant"
        )

    def command(self, target, request=1, epoch=None):
        self.room.command(
            "peer",
            dict(
                type="interior_intent",
                target=target,
                request=request,
                grant="grant",
                epoch=self.actor.epoch if epoch is None else epoch,
                building=self.room.building,
                zone=self.room.zone,
            ),
            0,
        )

    def test_route_and_blocked_destination(self):
        room, actor = self.room, self.actor
        nav = room.navigation
        self.assertNotIn("oven", actor.available)
        self.command("oven")
        room.tick(0, lambda _: True)
        self.assertEqual((actor.activity, actor.outcome), ("failed", "unreachable"))
        with self.assertRaisesRegex(ProtocolError, "Obsolete"):
            self.command("ingredients", 2, epoch=0)
        self.command("ingredients", 2)
        route = nav.route(actor.point, "ingredients")
        self.assertGreater(len(route), 1)
        self.assertFalse(nav.clear(actor.point, nav.markers["ingredients"]))
        self.assertFalse(nav.clear(nav.entry, (3.6, -1)))
        for index in range(200):
            previous = actor.point
            room.tick(index * INTERVAL, lambda _: True)
            self.assertTrue(nav.clear(previous, actor.point))
            self.assertLessEqual(math.dist(previous, actor.point), 1.3 * INTERVAL + 1e-9)
            if actor.activity == "arrived":
                break
        self.assertEqual(actor.point, nav.markers["ingredients"])
        self.assertEqual(actor.outcome, "arrived")
        self.command("water", 2)
        self.assertEqual(actor.target, "ingredients")

    def test_cognition_uses_only_eligible_destinations_and_headless_imports(self):
        obs = Observation(
            "NPC-007",
            "bobs-oven",
            "shop-floor",
            (0, 0, 0),
            0,
            "arrived",
            "counter",
            "arrived",
            ("water", "counter", "table"),
            (),
        )
        self.assertEqual(WorkstationRounds().decide(obs), Intention("table"))
        import subprocess

        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "import distributed.autonomous,sys;"
                "assert not any(n.split('.')[0] in {'glfw','OpenGL','numpy'} for n in sys.modules)",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class AutonomousNetworkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = lifecycle.ActiveTests()
        self.fixture.addCleanup = self.addCleanup
        await self.fixture.asyncSetUp()
        self.addAsyncCleanup(self.fixture.asyncTearDown)
        self.creds = self.fixture.enroll("bob", "ai", "ai_actor", "NPC-007")

    async def wait_for(self, predicate):
        async with asyncio.timeout(5):
            while not (value := predicate()):
                await asyncio.sleep(0.01)
        return value

    def client(self, credentials, asset="female_pilot"):
        tls = RuntimeTLS.load(credentials[2], server=False)
        connection = Connection("127.0.0.1", self.fixture.port, 4, tls=tls, asset=asset)
        self.addAsyncCleanup(asyncio.to_thread, connection.close)
        return connection

    async def enter(self, connection):
        world = self.fixture.server
        avatar = world.registry.objects[connection.avatar]
        avatar.state["position"] = list(BOBS_OVEN.exit_position)
        self.assertTrue(connection.request_building(BOBS_OVEN.identity, True))
        result = await self.wait_for(connection.take_building_outcome)
        self.assertTrue(result["accepted"], result)
        return avatar.state["position"].copy()

    async def test_admission_and_private_replication_recovery_and_revocation(self):
        world = self.fixture.server
        bob = self.client(self.creds, "baker_bob")
        await asyncio.to_thread(bob.open)
        await self.wait_for(bob.interior_snapshot)
        self.assertEqual(bob.snapshot(), {})
        duplicate = self.client(self.creds, "baker_bob")
        with self.assertRaisesRegex(ConnectionError, "character_in_use"):
            await asyncio.to_thread(duplicate.open)
        reader, writer = await self.fixture.connect(self.fixture.first[2])
        writer.write(lifecycle.HELLO)
        await writer.drain()
        await read_frame(reader)
        await read_frame(reader)
        writer.write(encode(message("register", asset="baker_bob")))
        await writer.drain()
        self.assertEqual((await read_frame(reader))[0]["code"], "unsupported_asset")
        writer.close()
        kara, observer = self.client(self.fixture.first), self.client(self.fixture.second)
        for viewer in (kara, observer):
            await asyncio.to_thread(viewer.open)
            self.assertIsNone(viewer.interior_snapshot())
            self.assertNotIn(bob.avatar, viewer.snapshot())
        exterior = await self.enter(kara)
        self.assertIsNone(observer.interior_snapshot())
        await self.enter(observer)
        self.assertEqual(kara.interior_snapshot()["building"], BOBS_OVEN.identity)
        self.assertEqual(
            {row["id"] for row in observer.interior_snapshot()["occupants"]},
            {bob.avatar, kara.avatar, observer.avatar},
        )
        initial = next(
            row for row in kara.interior_snapshot()["occupants"] if row["id"] == kara.avatar
        )
        self.assertTrue(
            kara.send_interior(
                "interior_input",
                control_generation=initial["control_generation"],
                first_step=1,
                inputs=[[1, 0, 0]] * 6,
            )
        )
        await self.wait_for(
            lambda: any(
                row["id"] == kara.avatar and row["position"] != initial["position"]
                for row in kara.interior_snapshot()["occupants"]
            )
        )
        self.assertEqual(world.registry.objects[kara.avatar].state["position"], exterior)
        runtime = AutonomousRuntime(bob, "NPC-007", WorkstationRounds())
        runtime.step(time.monotonic())
        actor = world.interior.actors[bob.avatar]
        await self.wait_for(lambda: actor.moving)

        def scoped_row(viewer):
            return next(
                row for row in viewer.interior_snapshot()["occupants"] if row["id"] == bob.avatar
            )

        await self.wait_for(lambda: scoped_row(kara)["moving"] and scoped_row(observer)["moving"])
        self.assertEqual(scoped_row(kara)["task"], scoped_row(observer)["task"])
        await asyncio.to_thread(bob.close)
        await self.wait_for(lambda: actor.activity == "stopped")
        stopped, epoch = actor.point, actor.epoch
        await self.wait_for(lambda: scoped_row(kara)["activity"] == "stopped")
        restarted = self.client(self.creds, "baker_bob")
        await asyncio.to_thread(restarted.open)
        await self.wait_for(restarted.interior_snapshot)
        self.assertEqual(actor.point, stopped)
        self.assertGreater(actor.epoch, epoch)
        self.fixture.revoke(self.creds[1], "client")
        await self.wait_for(lambda: actor.activity == "stopped" and restarted.failure is not None)
        self.assertEqual(actor.point, stopped)
        self.assertTrue(kara.request_building(BOBS_OVEN.identity, False))
        self.assertTrue((await self.wait_for(kara.take_building_outcome))["accepted"])
        self.assertIsNone(kara.interior_snapshot())

    async def test_checkpoint_restores_pose_without_lease(self):
        world = self.fixture.server
        path = self.fixture.folder / "checkpoints.sqlite3"
        access = AccessStore(world.access.path, "development", persistent=True)
        self.addCleanup(access.close)
        world.access = access
        checkpoints = Checkpoints(access, path, initialize=True)
        world.registry.recovery = {}
        checkpoints.load(world)
        config = world.interior.configs["baker_bob"]
        actor = world.interior.admit_actor(config["character_id"], config["asset"], "peer", "grant")
        world.interior.intent(actor, "water")
        for index in range(30):
            world.interior.tick(index * INTERVAL, lambda _: True)
        old = actor.point, actor.yaw
        checkpoints.flush(world, final=True)
        recovered_access = AccessStore(world.access.path, "development", persistent=True)
        self.addCleanup(recovered_access.close)
        recovered = WorldServer("test", world.tls, recovered_access, recovery=True)
        Checkpoints(recovered_access, path).load(recovered)
        actor = recovered.interior.actors[actor.identity]
        self.assertEqual((actor.point, actor.yaw), old)
        self.assertIsNone(actor.session)
        self.assertFalse(actor.moving)
        self.assertEqual(actor.activity, "stopped")
