"""Authenticated protocol v4 station transitions and their atomic replica boundary."""

import asyncio
import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import patch

import test_lifecycle as lifecycle

from distributed.access import AccessStore
from distributed.arrival_view import recovery_view
from distributed.catalog import ARRIVAL
from distributed.connection import Connection
from distributed.graphical import chassis_attitude, restore_vehicle
from distributed.protocol import ProtocolError, encode, message, read_frame
from distributed.replica import Replica
from distributed.stations import exit_positions, transform
from distributed.tls import RuntimeTLS
from engine.game import Game
from game.world_manifest import load_manifest


class StationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fixture = lifecycle.ActiveTests()
        self.fixture.addCleanup = self.addCleanup
        await self.fixture.asyncSetUp()
        self.addAsyncCleanup(self.fixture.asyncTearDown)
        self.server = self.fixture.server
        access = AccessStore(
            self.fixture.store.path, "development", persistent=True, runtime_security=True
        )
        self.addCleanup(access.close)
        self.server.access = access
        self.registry = self.server.registry

    async def receive(self, pair, kind):
        async with asyncio.timeout(4):
            while True:
                frame, _ = await read_frame(pair[0])
                if frame["type"] == kind:
                    return frame

    async def send(self, pair, kind, value):
        pair[1].write(encode(message(kind, **value)))
        await pair[1].drain()

    async def controller(self, fixture=None, *, side=0):
        _, _, config = fixture or self.fixture.first
        reader, writer, peer = await self.fixture.register(config)
        avatar = self.registry.objects[self.registry.avatars[peer.identity]]
        jeep = self.registry.objects["hangar-jeep"]
        # Set a verified canonical approach location without running a long walk.
        if side is not None:
            avatar.state["position"] = list(
                exit_positions(self.registry, jeep, jeep.definition["stations"][0], avatar)
            )[side]
        return (reader, writer), peer, avatar.identity

    def intent(self, avatar_id, request=1, **overrides):
        return (
            dict(
                request=request,
                world_instance=self.server.instance,
                object_id="hangar-jeep",
                station_id="driver",
                epoch=self.registry.objects[avatar_id].epoch,
                revision=self.registry.objects["hangar-jeep"].revision,
            )
            | overrides
        )

    async def enter(self, pair, avatar):
        await self.send(pair, "station_enter", self.intent(avatar))
        change = await self.receive(pair, "changes")
        outcome = await self.receive(pair, "station_result")
        self.assertTrue(outcome["accepted"])
        self.assertEqual(change["revision"], outcome["revision"])
        return change

    async def ended(self, peer, jeep_state, grant):
        async with asyncio.timeout(4):
            while peer.identity in self.server.peers:
                await asyncio.sleep(0.01)
        jeep = self.registry.objects["hangar-jeep"]
        self.assertIsNone(jeep.occupancy)
        self.assertIsNone(jeep.authority)
        self.assertEqual(jeep.state, jeep_state)
        self.assertFalse(self.server.character_leases)
        self.assertNotIn(peer.identity, self.registry.avatars)
        self.assertEqual(
            sum(
                r["event"] == "simulation_grant_ended" and r["grant"] == grant
                for r in self.server.access.events()
            ),
            1,
        )

    def vehicle_update(self, **overrides):
        jeep = self.registry.objects["hangar-jeep"]
        return (
            dict(
                world_instance=self.server.instance,
                object_id=jeep.identity,
                grant=jeep.occupancy["grant"],
                epoch=jeep.epoch,
                avatar_id=jeep.occupancy["avatar"],
                state=jeep.state
                | {"sequence": jeep.state["sequence"] + 1, "tick": jeep.state["tick"] + 6},
            )
            | overrides
        )

    async def accept_vehicle(self, pair, proposal):
        await self.send(pair, "vehicle_update", proposal)
        batch = await self.receive(pair, "changes")
        ack = await self.receive(pair, "vehicle_ack")
        self.assertEqual(ack["revision"], batch["revision"])
        self.assertEqual(ack["sequence"], proposal["state"]["sequence"])
        self.assertEqual(ack["tick"], proposal["state"]["tick"])
        jeep, avatar = batch["objects"]
        self.assertEqual(jeep["state"], proposal["state"])
        self.assertEqual(avatar["id"], proposal["avatar_id"])
        self.assertEqual(avatar["occupancy"], jeep["occupancy"])
        self.assertEqual(
            avatar["state"]["position"], transform(jeep["state"], jeep["stations"][0]["position"])
        )
        return batch

    async def test_stationary_v4_contract_is_rejected_before_admission(self):
        pair = await self.fixture.connect(self.fixture.first[2])
        prior = self.server.compatibility | {"asset_contract": 1}
        await self.send(pair, "hello", {"compatibility": prior})
        self.assertEqual((await self.receive(pair, "error"))["code"], "world_mismatch")
        self.assertFalse(self.server.peers)

    async def test_vehicle_transfer_at_changed_position_and_late_join(self):
        first, _, a = await self.controller()
        await self.enter(first, a)
        proposal = self.vehicle_update()
        pose = proposal["state"]["position"]
        proposal["state"].update(
            position=[pose[0], pose[1], pose[2] + 3],
            orientation=[0, 0.25881904510252074, 0, 0.9659258262890683],
            parking_brake=False,
            linear_velocity=[0, 0, 2],
        )
        moving = await self.accept_vehicle(first, proposal)
        await self.send(first, "station_exit", self.intent(a, request=2))
        self.assertEqual((await self.receive(first, "station_result"))["code"], "station_unsafe")
        parked = self.vehicle_update()
        parked["state"].update(parking_brake=True, linear_velocity=[0, 0, 0])
        stopped = await self.accept_vehicle(first, parked)
        self.assertGreater(stopped["revision"], moving["revision"])

        late = await self.fixture.connect(self.fixture.second[2])
        await self.send(late, "hello", {"compatibility": self.server.compatibility})
        await self.receive(late, "welcome")
        replica = Replica()
        replica.initialize(await self.receive(late, "snapshot"))
        self.assertEqual(replica.objects["hangar-jeep"], stopped["objects"][0])
        await self.send(first, "station_exit", self.intent(a, request=3))
        release = await self.receive(first, "changes")
        self.assertTrue((await self.receive(first, "station_result"))["accepted"])
        replica.apply(await self.receive(late, "changes"))
        self.assertEqual(replica.objects["hangar-jeep"], release["objects"][0])
        await self.send(late, "disconnect", {})
        async with asyncio.timeout(4):
            while len(self.server.peers) != 1:
                await asyncio.sleep(0.01)

        second, _, b = await self.controller(self.fixture.second)
        await self.enter(second, b)
        self.assertEqual(
            self.registry.objects["hangar-jeep"].state["position"], parked["state"]["position"]
        )
        await self.send(first, "vehicle_update", parked)
        self.assertEqual((await self.receive(first, "error"))["code"], "unauthorized")
        second_update = self.vehicle_update()
        self.assertNotEqual(second_update["grant"], proposal["grant"])
        await self.accept_vehicle(second, second_update)
        await self.send(first, "disconnect", {})
        await self.send(second, "disconnect", {})
        async with asyncio.timeout(4):
            while self.server.peers:
                await asyncio.sleep(0.01)
        jeep = self.registry.objects["hangar-jeep"]
        self.assertEqual(jeep.state, second_update["state"])
        self.assertFalse(jeep.quarantined)
        self.assertIsNone(jeep.authority)
        events = self.server.access.events()
        for grant in (proposal["grant"], second_update["grant"]):
            self.assertEqual(
                [
                    row["event"]
                    for row in events
                    if row["grant"] == grant
                    and row["event"] in {"simulation_grant_created", "simulation_grant_ended"}
                ],
                ["simulation_grant_created", "simulation_grant_ended"],
            )
        self.assertTrue(
            any(
                row["event"] == "simulation_update"
                and row["outcome"] == "denied"
                and row["grant"] == parked["grant"]
                for row in events
            )
        )

    async def test_vehicle_publication_rejection_and_moving_disconnect(self):
        pair, peer, avatar = await self.controller()
        await self.enter(pair, avatar)
        before = self.registry.snapshot()
        valid = self.vehicle_update()
        for proposal, code in (
            (valid | {"grant": "old"}, "obsolete_grant"),
            (valid | {"epoch": 0}, "obsolete_epoch"),
            (valid | {"avatar_id": "avatar:other"}, "vehicle_members"),
            (valid | {"state": valid["state"] | {"tick": 0}}, "stale_update"),
            (valid | {"state": valid["state"] | {"sequence": 0}}, "stale_update"),
        ):
            await self.send(pair, "vehicle_update", proposal)
            self.assertEqual((await self.receive(pair, "error"))["code"], code)
            self.assertEqual(self.registry.snapshot(), before)
        for malformed in (
            {key: value for key, value in valid.items() if key != "avatar_id"},
            valid | {"state": valid["state"] | {"wheel_spin": [1, 2, 3]}},
        ):
            with self.assertRaises(ProtocolError):
                encode(message("vehicle_update", **malformed))
        valid["state"].update(parking_brake=False, linear_velocity=[0, 0, 3])
        await self.accept_vehicle(pair, valid)
        await self.send(pair, "disconnect", {})
        await self.ended(peer, valid["state"], valid["grant"])
        self.assertTrue(self.registry.objects["hangar-jeep"].quarantined)
        second, _, other = await self.controller(self.fixture.second)
        await self.send(second, "station_enter", self.intent(other))
        self.assertEqual((await self.receive(second, "station_result"))["code"], "station_unsafe")

    async def test_two_client_transport_applies_station_revisions_and_fences_publication(self):
        clients = []
        for fixture in (self.fixture.first, self.fixture.second):
            client = Connection(
                "127.0.0.1",
                self.fixture.port,
                4,
                tls=RuntimeTLS.load(fixture[2], server=False),
            )
            self.addAsyncCleanup(asyncio.to_thread, client.close)
            await asyncio.to_thread(client.open)
            clients.append(client)
        driver, observer = clients
        avatar = self.registry.objects[driver.avatar]
        jeep = self.registry.objects["hangar-jeep"]
        avatar.state["position"] = next(
            exit_positions(self.registry, jeep, jeep.definition["stations"][0], avatar)
        )
        for occupied in (True, False):
            self.assertTrue(driver.request_station("hangar-jeep", "driver"))
            async with asyncio.timeout(4):
                while (result := driver.take_station_outcome()) is None:
                    await asyncio.sleep(0.01)
                self.assertTrue(result["accepted"], result)
                revision = result["revision"]
                while observer.snapshot()["hangar-jeep"]["revision"] != revision:
                    await asyncio.sleep(0.01)
            for client in clients:
                rows = client.snapshot()
                self.assertEqual(rows["hangar-jeep"]["revision"], revision)
                self.assertEqual(rows[driver.avatar]["revision"], revision)
                self.assertEqual(bool(rows[driver.avatar].get("occupancy")), occupied)
                self.assertIsNone(client.failure)
            if occupied:
                driver.publish(avatar.state)
                self.assertIsNone(driver.pending)
                definition = load_manifest(ARRIVAL / "world.json")
                pilot_id = next(
                    e.identity for e in definition.entities if e.asset.kind == "character"
                )
                game = Game(
                    enemy_count=0,
                    world_manifest=replace(
                        definition, player_mode="ON_FOOT", controlled_entity=pilot_id
                    ),
                )
                self.addCleanup(game.world.terrain.dataset.close)
                scene = recovery_view(game)
                space = game.player_control.space
                space.interactive_obstacles = scene.named_obstacles
                vehicle = game.player_control.registry["hangar-jeep"].vehicle
                restore_vehicle(vehicle, driver.snapshot()["hangar-jeep"]["state"])
                start = vehicle.position.copy()
                vehicle.parking_brake = False
                ticks = sum(vehicle.update(1 / 120, space, throttle=1) for _ in range(120))
                self.assertGreater(vehicle.position[2], start[2] + 1)
                for sequence in (1, 2):
                    if sequence == 2:
                        vehicle.parking_brake = True
                        ticks += sum(vehicle.update(1 / 120, space, brake=True) for _ in range(120))
                    state = dict(
                        sequence=sequence,
                        tick=ticks,
                        position=vehicle.position.tolist(),
                        orientation=chassis_attitude(vehicle),
                        linear_velocity=vehicle.velocity.tolist(),
                        angular_velocity=[0, 0, 0],
                        wheel_heights=vehicle.wheel_heights.tolist(),
                        wheel_spin=vehicle.wheel_spin.tolist(),
                        steering=float(vehicle.steering),
                        parking_brake=vehicle.parking_brake,
                        supported=bool(vehicle.safely_supported(space.ground)),
                    )
                    update = self.vehicle_update(state=state)
                    self.assertTrue(driver.publish_vehicle(state, update["grant"]))
                    async with asyncio.timeout(4):
                        while (
                            any(
                                client.snapshot()["hangar-jeep"]["state"]["sequence"] != sequence
                                for client in clients
                            )
                            or driver.vehicle_inflight
                        ):
                            await asyncio.sleep(0.01)
                    self.assertEqual(
                        driver.snapshot()["hangar-jeep"], observer.snapshot()["hangar-jeep"]
                    )
                    applied = driver.snapshot()["hangar-jeep"]["revision"]
                    print(
                        f"JEEP TWO CLIENTS applied revision={applied} "
                        f"position={state['position']} occupant={driver.avatar}"
                    )

    async def test_entry_late_join_exit_and_duplicate_intents(self):
        pair, peer, avatar = await self.controller()
        initial, rows = self.registry.snapshot()
        replica = Replica()
        replica.initialize(message("snapshot", objects=rows, revision=initial))
        jeep_state = self.registry.objects["hangar-jeep"].state.copy()
        entry = self.intent(avatar)
        change = await self.enter(pair, avatar)
        replica.apply(change)
        jeep = self.registry.objects["hangar-jeep"]
        grant = jeep.occupancy["grant"]
        self.assertIsNone(self.registry.objects[avatar].authority)
        self.assertEqual(jeep.occupancy["character"], peer.character)
        self.assertEqual(replica.objects, {row["id"]: row for row in self.registry.snapshot()[1]})

        await self.send(pair, "station_enter", entry)
        self.assertTrue((await self.receive(pair, "station_result"))["accepted"])
        self.assertEqual(self.registry.revision, change["revision"])
        late = await self.fixture.connect(self.fixture.second[2])
        await self.send(late, "hello", {"compatibility": self.server.compatibility})
        await self.receive(late, "welcome")
        latest = await self.receive(late, "snapshot")
        late_replica = Replica()
        late_replica.initialize(latest)
        self.assertEqual(late_replica.objects, replica.objects)

        exit_intent = self.intent(avatar, request=2)
        await self.send(pair, "station_exit", exit_intent)
        change = await self.receive(pair, "changes")
        self.assertTrue((await self.receive(pair, "station_result"))["accepted"])
        replica.apply(change)
        late_replica.apply(await self.receive(late, "changes"))
        self.assertEqual(replica.objects, late_replica.objects)
        await self.send(pair, "station_exit", exit_intent)
        self.assertTrue((await self.receive(pair, "station_result"))["accepted"])
        self.assertEqual(self.registry.revision, change["revision"])
        walker = self.registry.objects[avatar]
        self.assertEqual(walker.authority, peer.identity)
        self.assertEqual(self.registry.objects["hangar-jeep"].state, jeep_state)
        self.assertIsNone(walker.occupancy)
        events = [e["event"] for e in self.server.access.events() if e["grant"] == grant]
        self.assertEqual(events, ["simulation_grant_created", "simulation_grant_ended"])

        await self.send(
            pair,
            "update",
            dict(
                object_id=avatar,
                epoch=entry["epoch"],
                state=walker.state | {"sequence": 1},
                activity="sleeping",
            ),
        )
        self.assertEqual((await self.receive(pair, "error"))["code"], "obsolete_epoch")
        await self.send(
            pair,
            "update",
            dict(
                object_id=avatar,
                epoch=walker.epoch,
                state=walker.state | {"sequence": 1},
                activity="sleeping",
            ),
        )
        self.assertEqual((await self.receive(pair, "motion_ack"))["accepted_sequence"], 1)

    async def test_concurrent_entry_and_occupied_station_denial(self):
        first, one, a = await self.controller()
        second, _, b = await self.controller(self.fixture.second)
        before = self.registry.revision
        await asyncio.gather(
            self.send(first, "station_enter", self.intent(a)),
            self.send(second, "station_enter", self.intent(b)),
        )
        outcomes = await asyncio.gather(
            self.receive(first, "station_result"), self.receive(second, "station_result")
        )
        self.assertEqual(sum(o["accepted"] for o in outcomes), 1)
        self.assertEqual(self.registry.revision, before + 1)
        loser, avatar = (second, b) if outcomes[0]["accepted"] else (first, a)
        await self.send(loser, "station_enter", self.intent(avatar, request=2))
        self.assertEqual((await self.receive(loser, "station_result"))["code"], "station_occupied")
        self.assertEqual(self.registry.revision, before + 1)
        winner = (
            one.identity
            if outcomes[0]["accepted"]
            else self.registry.objects[b].occupancy["session"]
        )
        with self.assertRaises(ProtocolError):
            self.registry.set_group("invalid", ("hangar-jeep", "trolley"), winner)

    async def test_remote_unregistered_and_stale_intents_are_atomic(self):
        unregistered = await self.fixture.connect(self.fixture.second[2])
        await self.send(unregistered, "hello", {"compatibility": self.server.compatibility})
        await self.receive(unregistered, "snapshot")
        pair, _, avatar = await self.controller(side=None)
        before = self.registry.snapshot()
        await self.send(unregistered, "station_enter", self.intent(avatar))
        self.assertEqual(
            (await self.receive(unregistered, "station_result"))["code"],
            "station_character_required",
        )
        for n, overrides, code in (
            (1, {}, "station_unreachable"),
            (2, {"epoch": 0}, "obsolete_epoch"),
            (3, {"revision": 1}, "stale_transaction"),
            (4, {"world_instance": "prior"}, "wrong_world_instance"),
        ):
            await self.send(pair, "station_enter", self.intent(avatar, n, **overrides))
            self.assertEqual((await self.receive(pair, "station_result"))["code"], code)
        self.assertEqual(self.registry.snapshot(), before)

    async def test_stationary_publication_fence_and_obstructed_exit(self):
        pair, peer, avatar = await self.controller()
        await self.enter(pair, avatar)
        before = self.registry.snapshot()
        for identity, code in (
            ("hangar-jeep", "station_movement_disabled"),
            (avatar, "unauthorized"),
        ):
            obj = self.registry.objects[identity]
            proposal = {
                key: obj.state[key]
                for key in (
                    "tick",
                    "position",
                    "orientation",
                    "linear_velocity",
                    "angular_velocity",
                )
            } | {"sequence": 1, "clip": "Idle"}
            await self.send(
                pair,
                "update",
                dict(
                    object_id=identity,
                    state=proposal,
                    epoch=obj.epoch,
                    activity="sleeping",
                ),
            )
            result = await self.receive(pair, "error")
            self.assertEqual(result["code"], code)
        with patch.object(self.registry, "safe_location_point", return_value=False):
            await self.send(pair, "station_exit", self.intent(avatar, request=2))
            self.assertEqual(
                (await self.receive(pair, "station_result"))["code"], "station_unsafe_exit"
            )
        self.assertEqual(self.registry.snapshot(), before)
        self.assertIsNotNone(self.registry.occupant(peer.identity))

    async def test_mandatory_accounting_failure_prevents_grant_visibility(self):
        pair, peer, avatar = await self.controller()
        jeep_before = self.registry.objects["hangar-jeep"].wire()
        event = self.server.access.event

        def fail_grant(kind, *args, **kwargs):
            if kind == "simulation_grant_created":
                raise sqlite3.OperationalError("injected station accounting failure")
            return event(kind, *args, **kwargs)

        with patch.object(self.server.access, "event", side_effect=fail_grant):
            await self.send(pair, "station_enter", self.intent(avatar))
            self.assertEqual(await asyncio.wait_for(pair[0].read(), 3), b"")
        self.assertEqual(self.registry.objects["hangar-jeep"].wire(), jeep_before)
        self.assertFalse(self.registry.occupant(peer.identity))

    async def revoke_case(self, action):
        pair, peer, avatar = await self.controller()
        await self.enter(pair, avatar)
        jeep = self.registry.objects["hangar-jeep"]
        state = jeep.state.copy()
        grant = jeep.occupancy["grant"]
        action(pair, peer, grant)
        await self.ended(peer, state, grant)

    async def test_explicit_driver_grant_withdrawal_releases_occupancy(self):
        await self.revoke_case(lambda _, peer, grant: self.fixture.store.revoke_grant(grant))

    async def test_principal_suspension_releases_occupancy(self):
        await self.revoke_case(
            lambda _, peer, grant: self.fixture.store.set_enabled(peer.credential.principal, False)
        )

    async def test_credential_suspension_releases_occupancy(self):
        await self.revoke_case(
            lambda _, peer, grant: self.fixture.store.change_credential(
                peer.credential.fingerprint, "suspended"
            )
        )

    async def test_crl_revocation_releases_occupancy(self):
        await self.revoke_case(lambda *_: self.fixture.revoke(self.fixture.first[1], "client"))

    async def test_abrupt_transport_cleanup(self):
        await self.revoke_case(lambda pair, *_: pair[1].transport.abort())

    async def test_coordinator_shutdown_releases_occupancy(self):
        pair, peer, avatar = await self.controller()
        await self.enter(pair, avatar)
        jeep = self.registry.objects["hangar-jeep"]
        await self.server.close()
        await self.ended(peer, jeep.state, jeep.occupancy["grant"])

    async def test_orderly_disconnect_replicates_atomic_release_and_removal(self):
        pair, peer, avatar = await self.controller()
        await self.enter(pair, avatar)
        jeep = self.registry.objects["hangar-jeep"]
        late = await self.fixture.connect(self.fixture.second[2])
        await self.send(late, "hello", {"compatibility": self.server.compatibility})
        replica = Replica()
        replica.initialize(await self.receive(late, "snapshot"))
        await self.send(pair, "disconnect", {})
        change = await self.receive(late, "changes")
        self.assertEqual(change["removed"], [avatar])
        replica.apply(change)
        self.assertEqual(replica.objects, {row["id"]: row for row in self.registry.snapshot()[1]})
        await self.ended(peer, jeep.state, jeep.occupancy["grant"])
