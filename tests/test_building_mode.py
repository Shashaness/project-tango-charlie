"""Building-mode geometry, lifecycle isolation and authenticated portal regression."""

import asyncio
import random
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import test_lifecycle as lifecycle

from distributed.connection import Connection
from distributed.tls import RuntimeTLS
from engine.building_renderer import BuildingRenderer
from game.building_definitions import BOBS_OVEN
from game.building_mode import ActivityController, ActivityPhase, load_room
from game.gameplay_modes import GameplayModes, Mode


class BuildingGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.room = load_room(BOBS_OVEN)

    def test_floor_edges_and_marker_geometry(self):
        floor = self.room.floor
        self.assertAlmostEqual(floor.elevation, -0.00538544)
        for axis in (0, 2):
            for edge in (floor.low, floor.high):
                point = np.zeros(4)
                point[axis], point[3] = edge[axis], 1.0
                self.assertTrue(floor.blocked((floor.matrix @ point)[:3]))
        self.assertFalse(floor.blocked(self.room.entry))
        self.assertEqual(set(self.room.markers), set(BOBS_OVEN.activities))
        self.assertFalse(self.room.interior.find_node("oven").meshes)
        self.assertTrue(self.room.interior.find_node("bobs_oven").meshes)

    def test_interior_render_list_excludes_only_wall_node(self):
        renderer = BuildingRenderer.__new__(BuildingRenderer)
        renderer.meshes = {}
        renderer.textures = {}
        with (
            patch("engine.building_renderer.Mesh") as mesh,
            patch("engine.building_renderer.upload_base_color", side_effect=range(1, 7)) as upload,
        ):
            outside = renderer.prepare(self.room.exterior, ())
            inside = renderer.prepare(self.room.interior, BOBS_OVEN.walls)
        self.assertEqual((len(outside), len(inside)), (8, 7))
        self.assertEqual(mesh.call_count, 8)
        self.assertEqual(upload.call_count, 6)
        self.assertEqual(sum(bool(texture) for _, _, texture, _ in outside), 6)
        self.assertEqual(sum(bool(texture) for _, _, texture, _ in inside), 5)

    def test_activity_changes_destination_and_idles_at_markers(self):
        bob = ActivityController(self.room.markers, random.Random(4))
        observed = []
        for _ in range(2400):
            bob.update(0.025)
            self.assertFalse(self.room.floor.blocked(bob.position))
            if bob.phase is ActivityPhase.IDLE and (
                not observed or observed[-1] != bob.destination
            ):
                observed.append(bob.destination)
                np.testing.assert_array_equal(bob.position, self.room.markers[bob.destination])
                self.assertGreaterEqual(bob.remaining, 1)
                self.assertLessEqual(bob.remaining, 2)
        self.assertGreater(len(observed), 3)

    def test_only_active_renderer_submits_and_failed_load_keeps_normal(self):
        modes = GameplayModes.__new__(GameplayModes)
        modes.mode = Mode.BUILDING
        modes.pending = None
        modes.waiting = False
        modes.size = 800, 600
        modes.normal = Mock()
        modes.building = Mock()
        modes.building.render.return_value = 9
        modes.interior_draws = 0
        modes.render()
        modes.normal.render.assert_not_called()
        self.assertEqual(modes.interior_draws, 9)
        modes.mode = Mode.NORMAL
        modes.building = None
        modes.rooms = {}
        modes.failed = {BOBS_OVEN.identity: "bad asset"}
        modes.game = SimpleNamespace(player_control=SimpleNamespace(message=""))
        modes.pending = BOBS_OVEN.identity, True
        modes.perform(*modes.pending)
        self.assertIsNone(modes.pending)
        self.assertEqual(modes.mode, Mode.NORMAL)
        self.assertIn("bad asset", modes.game.player_control.message)


class BuildingNetworkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = lifecycle.ActiveTests()
        self.fixture.addCleanup = self.addCleanup
        await self.fixture.asyncSetUp()
        self.addAsyncCleanup(self.fixture.asyncTearDown)

    async def client(self, credentials):
        config = credentials[2]
        client = Connection(
            "127.0.0.1", self.fixture.port, 4, tls=RuntimeTLS.load(config, server=False)
        )
        self.addAsyncCleanup(asyncio.to_thread, client.close)
        return await asyncio.to_thread(client.open)

    async def wait_for(self, predicate):
        async with asyncio.timeout(4):
            while not (result := predicate()):
                await asyncio.sleep(0.01)
            return result

    async def transition(self, client, entering):
        self.assertTrue(client.request_building(BOBS_OVEN.identity, entering))
        return await self.wait_for(client.take_building_outcome)

    async def test_authoritative_portal_and_twenty_round_trips(self):
        a = await self.client(self.fixture.first)
        b = await self.client(self.fixture.second)
        world = self.fixture.server
        self.assertFalse((await self.transition(a, True))["accepted"])
        host = world.registry.objects[a.avatar]
        host.state = host.state | {"position": list(BOBS_OVEN.exit_position)}
        char = world.peers[a.session].character
        for attempt in range(20):
            result = await self.transition(a, True)
            self.assertTrue(result["accepted"], result)
            snapshot = a.snapshot()[a.avatar]
            self.assertIsNone(snapshot["authority"])
            self.assertEqual(snapshot["building"], BOBS_OVEN.identity)
            await self.wait_for(lambda: b.snapshot()[a.avatar].get("building"))
            if attempt == 0:
                published, pings = a.published, a.ping_count
                a.publish(snapshot["state"] | {"position": [0, 0, 0]})
                await self.wait_for(lambda: a.ping_count > pings)
                self.assertEqual(a.published, published)
                self.assertIsNone(a.failure)
            result = await self.transition(a, False)
            self.assertTrue(result["accepted"], result)
            current = a.snapshot()[a.avatar]
            self.assertNotIn("building", current)
            self.assertEqual(current["authority"], a.session)
            self.assertEqual(current["state"]["position"], list(BOBS_OVEN.exit_position))
        self.assertEqual(world.peers[a.session].character, char)
        self.assertEqual(set(world.registry.avatars.values()), {a.avatar, b.avatar})
