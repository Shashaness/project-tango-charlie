"""Protocol, delegated authority, and process lifecycle tests."""

import asyncio
import json
import math
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from distributed import launcher
from distributed.access import AccessStore
from distributed.catalog import load_catalog
from distributed.connection import Connection
from distributed.protocol import HEADER, MAX_PAYLOAD, ProtocolError, encode, message, read_frame
from distributed.server import WorldServer, listen
from distributed.tls import RuntimeTLS
from game.player_control import Pilot
from tools import ptc_local_tls
from tools.check_movement_acceptance import FlatSpace

ROOT = Path(__file__).resolve().parents[1]
COMPATIBILITY, CATALOG = load_catalog()


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_and_coalesced_frames(self):
        left, right = message("hello", compatibility=COMPATIBILITY), message("ping", nonce=7)
        first, second = encode(left), encode(right)
        reader = asyncio.StreamReader()
        task = asyncio.create_task(read_frame(reader))
        for byte in first[:-1]:
            reader.feed_data(bytes([byte]))
            await asyncio.sleep(0)
            self.assertFalse(task.done())
        reader.feed_data(first[-1:] + second)
        self.assertEqual(await task, (left, len(first)))
        self.assertEqual(await read_frame(reader), (right, len(second)))

    async def test_invalid_frames(self):
        for frame in (
            HEADER.pack(MAX_PAYLOAD + 1),
            HEADER.pack(0),
            HEADER.pack(1) + b"\xff",
            HEADER.pack(3) + b"NaN",
            HEADER.pack(13) + b'{"v":1,"v":1}',
        ):
            with self.subTest(frame=frame), self.assertRaises(ProtocolError):
                reader = asyncio.StreamReader()
                reader.feed_data(frame)
                reader.feed_eof()
                await read_frame(reader)

    def test_state_and_message_validation(self):
        for value in (message("ping", nonce=True), message("hello", extra=1), message("bad")):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                encode(value)
        with self.assertRaises(ProtocolError) as failure:
            encode({"type": "hello", "v": 3})
        self.assertEqual(failure.exception.code, "version_mismatch")
        complete = {
            "sequence": 1,
            "tick": 1,
            "position": [0, 0, 0],
            "orientation": [0, 0, 0, 1],
            "linear_velocity": [0, 0, 0],
            "angular_velocity": [0, 0, 0],
            "clip": "Idle",
        }
        for invalid in (
            {"position": [0, float("inf"), 0]},
            {"orientation": [0, 0, 0, 0]},
            {"linear_velocity": [0, False, 0]},
            {"tick": -1},
        ):
            with self.subTest(value=invalid), self.assertRaises(ProtocolError):
                encode(
                    message(
                        "update",
                        object_id="avatar:one",
                        state=complete | invalid,
                        epoch=1,
                        activity="active",
                    )
                )


class LocalFixture:
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="ptc-test-tls-")
        cls.addClassCleanup(directory.cleanup)
        cls.credentials = Path(directory.name)
        ptc_local_tls.provision(cls.credentials, ("CHAR-000", "NPC-001"))


class ServerTests(LocalFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tls = [
            RuntimeTLS.load(self.credentials / name / "tls.json", server=False)
            for name in ("client", "client-2")
        ]
        self.server = WorldServer(
            "tango_charlie",
            RuntimeTLS.load(self.credentials / "server/tls.json", server=True),
            AccessStore(self.credentials / "identity.sqlite3", "local"),
        )
        self.listener = await listen(self.server, "127.0.0.1", 0)
        self.port = self.listener.sockets[0].getsockname()[1]
        self.clients = []

    async def asyncTearDown(self):
        self.listener.close()
        await self.server.close()
        self.listener.abort_clients()
        await self.listener.wait_closed()
        for _, writer in self.clients:
            writer.close()
            await writer.wait_closed()

    async def connect(self, client=None):
        tls = self.tls[len(self.clients) % len(self.tls) if client is None else client]
        pair = await asyncio.open_connection(
            "127.0.0.1", self.port, ssl=tls.context, server_hostname=tls.server_name
        )
        self.clients.append(pair)
        return pair

    async def receive(self, pair, kind):
        value, _ = await asyncio.wait_for(read_frame(pair[0]), 2)
        self.assertEqual(value["type"], kind)
        return value

    async def send(self, pair, kind, **data):
        pair[1].write(encode(message(kind, **data)))
        await pair[1].drain()

    async def join(self):
        pair = await self.connect()
        await self.send(pair, "hello", compatibility=COMPATIBILITY)
        welcome = await self.receive(pair, "welcome")
        snapshot = await self.receive(pair, "snapshot")
        return pair, welcome, snapshot

    async def register(self, pair):
        await self.send(pair, "register", asset="female_pilot")
        row = (await self.receive(pair, "registered"))["object"]
        assignment = await self.receive(pair, "authority")
        self.assertEqual(
            (assignment["object_id"], assignment["session"]), (row["id"], row["authority"])
        )
        return row

    async def test_two_writers_snapshot_routing_disconnect_and_reconnect(self):
        left, one, empty = await self.join()
        self.assertEqual({row["id"] for row in empty["objects"]}, set(CATALOG))
        obj = await self.register(left)
        right, two, snapshot = await self.join()
        self.assertEqual(snapshot["objects"][-1], obj)
        self.assertEqual(snapshot["objects"][:-1], empty["objects"])
        self.assertNotEqual(one["session"], two["session"])
        self.assertEqual(one["world_instance"], two["world_instance"])
        second = await self.register(right)
        self.assertNotEqual(obj["id"], second["id"])
        await self.receive(left, "registered")
        await self.receive(left, "authority")

        updated = obj["state"] | {"sequence": 1, "tick": 5}
        await self.send(
            left,
            "update",
            object_id=obj["id"],
            state=updated,
            epoch=obj["epoch"],
            activity="active",
        )
        routed = await self.receive(right, "state")
        self.assertEqual(routed["state"], updated)
        self.assertEqual(self.server.registry.objects[obj["id"]].state, updated)

        for pair, identity, code in (
            (right, obj["id"], "unauthorized"),
            (left, "unknown", "unknown_object"),
            (left, obj["id"], "stale_update"),
        ):
            await self.send(
                pair,
                "update",
                object_id=identity,
                state=updated,
                epoch=obj["epoch"],
                activity="active",
            )
            self.assertEqual((await self.receive(pair, "error"))["code"], code)
        registry = self.server.registry
        before = registry.revision, registry.objects[obj["id"]].wire()
        await self.send(
            left,
            "update",
            object_id=obj["id"],
            epoch=obj["epoch"],
            activity="active",
            state=updated | {"sequence": 2, "tick": 6, "position": [4, 5, 6]},
        )
        correction = await self.receive(left, "motion_correction")
        self.assertEqual(correction["state"], updated)
        self.assertEqual(correction["accepted_sequence"], updated["sequence"])
        self.assertEqual(correction["sequence"], 2)
        self.assertEqual((registry.revision, registry.objects[obj["id"]].wire()), before)
        await self.send(right, "ping", nonce=17)
        self.assertEqual((await self.receive(right, "pong"))["nonce"], 17)
        resume = {
            key: correction[key]
            for key in ("world_instance", "object_id", "epoch", "session", "correction")
        }
        await self.send(left, "resume_motion", **(resume | {"epoch": 0}))
        self.assertEqual((await self.receive(left, "error"))["code"], "stale_correction")
        await self.send(
            left,
            "update",
            object_id=obj["id"],
            epoch=obj["epoch"],
            activity="active",
            state=updated | {"sequence": 3, "tick": 7},
        )
        await self.send(left, "ping", nonce=18)
        self.assertEqual((await self.receive(left, "pong"))["nonce"], 18)
        self.assertEqual(self.server.categories["motion:discarded_in_flight"], 1)
        self.assertEqual((registry.revision, registry.objects[obj["id"]].wire()), before)
        await self.send(left, "resume_motion", **resume)
        # The rejected proposal did not consume its sequence.
        accepted = updated | {"sequence": 2, "tick": 6}
        await self.send(
            left,
            "update",
            object_id=obj["id"],
            epoch=obj["epoch"],
            activity="sleeping",
            state=accepted,
        )
        self.assertEqual((await self.receive(right, "state"))["state"], accepted)
        ack = await self.receive(left, "motion_ack")
        self.assertEqual(ack["accepted_sequence"], accepted["sequence"])
        before = registry.revision, registry.objects[obj["id"]].wire()
        left[1].write(encode(ack))
        await left[1].drain()
        self.assertEqual((await self.receive(left, "error"))["code"], "unexpected_message")
        self.assertEqual((registry.revision, registry.objects[obj["id"]].wire()), before)
        self.assertEqual(self.server.updates, 2)
        self.assertEqual(self.server.forwarded, 2)
        self.assertGreater(self.server.bytes_out, 0)
        await self.send(left, "disconnect")
        self.assertEqual((await self.receive(right, "removed"))["object_id"], obj["id"])
        self.assertNotIn(obj["id"], self.server.registry.objects)
        newcomer, three, latest = await self.join()
        self.assertEqual(latest["objects"][-1], second)
        self.assertEqual(latest["objects"][:-1], empty["objects"])
        self.assertNotIn(three["session"], {one["session"], two["session"]})
        await self.send(newcomer, "ping", nonce=42)
        self.assertEqual((await self.receive(newcomer, "pong"))["nonce"], 42)

    async def test_authored_gate_collision_issues_origin_only_correction(self):
        registry = self.server.registry
        registry.spawns[0] = [254.4, 0, 4475]
        controller, _, _ = await self.join()
        pilot = await self.register(controller)
        observer, _, _ = await self.join()
        obj = registry.objects[pilot["id"]]
        before = obj.state, obj.motion_budget, registry.revision
        proposal = obj.state | {"sequence": 1, "tick": 36, "position": [255.6, 0, 4475]}
        await self.send(
            controller,
            "update",
            object_id=obj.identity,
            epoch=obj.epoch,
            state=proposal,
            activity="active",
        )
        correction = await self.receive(controller, "motion_correction")
        self.assertEqual(correction["state"], before[0])
        self.assertEqual((obj.state, obj.motion_budget, registry.revision), before)
        self.assertTrue(
            any(row["reason"] == "invalid_collision" for row in self.server.access.events())
        )
        await self.send(observer, "ping", nonce=12)
        self.assertEqual((await self.receive(observer, "pong"))["nonce"], 12)
        await self.send(
            controller,
            "resume_motion",
            **{
                key: correction[key]
                for key in ("world_instance", "object_id", "epoch", "session", "correction")
            },
        )
        self.server.on_change("main_gate", {"progress": 1, "locked": False})
        await self.receive(observer, "changes")
        await self.receive(controller, "changes")
        await self.send(
            controller,
            "update",
            object_id=obj.identity,
            epoch=obj.epoch,
            state=proposal,
            activity="active",
        )
        self.assertEqual((await self.receive(observer, "state"))["state"], proposal)
        self.assertEqual(self.server.recovery_completed, 1)

    async def test_persistent_invalid_motion_ends_only_the_transient_grant(self):
        self.server.registry.spawns[0] = [254.4, 0, 4475]
        controller, welcome, _ = await self.join()
        pilot = await self.register(controller)
        observer, _, _ = await self.join()
        for sequence in range(1, 8):
            pose = pilot["state"] | {"sequence": sequence, "tick": 36, "position": [255.6, 0, 4475]}
            await self.send(
                controller,
                "update",
                object_id=pilot["id"],
                epoch=pilot["epoch"],
                state=pose,
                activity="active",
            )
            if sequence < 7:
                correction = await self.receive(controller, "motion_correction")
                await self.send(
                    controller,
                    "resume_motion",
                    **{
                        key: correction[key]
                        for key in ("world_instance", "object_id", "epoch", "session", "correction")
                    },
                )
        error = await self.receive(controller, "error")
        self.assertEqual(error["code"], "persistent_invalid_motion")
        self.assertEqual((await self.receive(observer, "removed"))["object_id"], pilot["id"])
        self.assertEqual(self.server.updates, 0)
        ended = [
            row
            for row in self.server.access.events()
            if row["event"] == "simulation_grant_ended" and row["session"] == welcome["session"]
        ]
        self.assertEqual(ended[0]["reason"], "persistent_invalid_motion")
        retry, _, _ = await self.join()
        self.assertNotEqual((await self.register(retry))["id"], pilot["id"])

    async def test_real_client_recovers_twice_after_delayed_publication(self):
        connection = Connection("127.0.0.1", self.port, 3, tls=self.tls[0])
        await asyncio.to_thread(connection.open)
        try:
            spawn = connection.snapshot()[connection.avatar]["state"]
            pilot = Pilot(spawn["position"], (0, 0, 1))
            space = FlatSpace(pilot.position[1])
            obj = self.server.registry.objects[connection.avatar]
            sequence = 0

            def restore(state):
                heading = 2 * math.atan2(state["orientation"][1], state["orientation"][3])
                distance = math.dist(pilot.position, state["position"])
                pilot.restore_checkpoint(
                    state["position"],
                    (math.sin(heading), 0, math.cos(heading)),
                    state["linear_velocity"],
                    state["tick"],
                    state["clip"],
                    space,
                )
                return distance

            def advance(dt):
                nonlocal sequence
                pilot.update(dt, space, 1, steer=1)
                sequence += 1
                yaw = pilot.heading
                connection.publish(
                    dict(
                        sequence=sequence,
                        tick=round(pilot.elapsed * 120),
                        clip=pilot.clip,
                        position=pilot.position.tolist(),
                        orientation=[0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
                        linear_velocity=pilot.velocity.tolist(),
                        angular_velocity=[0, -math.tau / 3, 0],
                    )
                )

            for attempt in (1, 2):
                for _ in range(5):
                    await asyncio.sleep(0.06)
                    advance(0.05)
                await asyncio.sleep(0.1)
                before = obj.revision, obj.state, obj.motion_budget
                await asyncio.sleep(0.8)
                advance(0.8)
                async with asyncio.timeout(2):
                    while not connection.restore_pending(restore):
                        self.assertIsNone(connection.failure)
                        await asyncio.sleep(0.01)
                self.assertEqual((obj.revision, obj.state, obj.motion_budget), before)
                self.assertEqual(connection.motion_rejections, attempt)
                async with asyncio.timeout(2):
                    while obj.revision == before[0]:
                        await asyncio.sleep(0.06)
                        advance(0.05)
                self.assertIsNone(connection.failure)
            self.assertEqual(self.server.recovery_completed, 2)
            self.assertGreater(self.server.recovery_max_ms, 0)
            self.assertGreater(connection.max_prediction_error_m, 1)
            self.assertGreater(connection.acknowledgments, 0)
        finally:
            await asyncio.to_thread(connection.close)

    async def test_lifecycle_fences_pending_checkpoint(self):
        for expected in ("simulation_grant_revoked", "credential_suspended", "principal_suspended"):
            with self.subTest(reason=expected):
                controller, welcome, _ = await self.join()
                pilot = await self.register(controller)
                await self.send(
                    controller,
                    "update",
                    object_id=pilot["id"],
                    epoch=pilot["epoch"],
                    state=pilot["state"] | {"sequence": 1, "linear_velocity": [0, 0, 7]},
                    activity="active",
                )
                correction = await self.receive(controller, "motion_correction")
                peer = self.server.peers[welcome["session"]]
                if expected == "simulation_grant_revoked":
                    self.server.access.revoke_grant(peer.grant)
                elif expected == "principal_suspended":
                    principal = peer.credential.principal
                    self.server.access.set_enabled(principal, False)
                    self.addCleanup(self.server.access.set_enabled, principal, True)
                else:
                    self.server.access.change_credential(peer.credential.fingerprint, "suspended")
                    self.addCleanup(
                        self.server.access.change_credential,
                        peer.credential.fingerprint,
                        "active",
                        checked=peer.credential,
                    )
                await self.send(
                    controller,
                    "resume_motion",
                    **{
                        key: correction[key]
                        for key in ("world_instance", "object_id", "epoch", "session", "correction")
                    },
                )
                self.assertEqual((await self.receive(controller, "error"))["code"], expected)
                self.assertEqual(self.server.updates, 0)

    async def test_missing_resume_times_out_the_transient_grant(self):
        controller, welcome, _ = await self.join()
        pilot = await self.register(controller)
        with patch("distributed.server.CORRECTION_TIMEOUT", 0.15):
            await self.send(
                controller,
                "update",
                object_id=pilot["id"],
                epoch=pilot["epoch"],
                state=pilot["state"] | {"sequence": 1, "linear_velocity": [0, 0, 7]},
                activity="active",
            )
            await self.receive(controller, "motion_correction")
        async with asyncio.timeout(3):
            while welcome["session"] in self.server.peers:
                await asyncio.sleep(0.02)
        ended = [
            row
            for row in self.server.access.events()
            if row["event"] == "simulation_grant_ended" and row["session"] == welcome["session"]
        ]
        self.assertEqual(ended[0]["reason"], "motion_recovery_timeout")
        self.assertEqual(self.server.updates, 0)

    async def test_airborne_pose_expires_if_controller_stops_publishing(self):
        controller, welcome, _ = await self.join()
        pilot = await self.register(controller)
        observer, _, _ = await self.join()
        x, y, z = pilot["state"]["position"]
        jump = pilot["state"] | {
            "sequence": 1,
            "tick": 12,
            "position": [x, y + 0.45, z],
            "linear_velocity": [0, 4.25, 0],
        }
        with patch("distributed.server.AIRBORNE_PUBLICATION_TIMEOUT", 0.15):
            await self.send(
                controller,
                "update",
                object_id=pilot["id"],
                epoch=pilot["epoch"],
                state=jump,
                activity="active",
            )
            self.assertEqual((await self.receive(observer, "state"))["state"], jump)
            await self.send(controller, "ping", nonce=20)
            await self.receive(controller, "motion_ack")
            self.assertEqual((await self.receive(controller, "pong"))["nonce"], 20)
            self.assertEqual((await self.receive(observer, "removed"))["object_id"], pilot["id"])
        ended = [
            row
            for row in self.server.access.events()
            if row["event"] == "simulation_grant_ended" and row["session"] == welcome["session"]
        ]
        self.assertEqual(ended[0]["reason"], "airborne_publication_timeout")

    async def test_live_observer_read_pause_preserves_order_and_peer_progress(self):
        controller, _, _ = await self.join()
        pilot = await self.register(controller)
        delayed, _, _ = await self.join()
        healthy, _, _ = await self.join()
        transport = delayed[1].transport
        transport.pause_reading()
        try:
            for sequence in range(1, 21):
                pose = pilot["state"] | {"sequence": sequence, "tick": sequence * 6}
                await self.send(
                    controller,
                    "update",
                    object_id=pilot["id"],
                    epoch=pilot["epoch"],
                    state=pose,
                    activity="active",
                )
                healthy_state = await self.receive(healthy, "state")
                self.assertEqual(healthy_state["state"]["sequence"], sequence)
                await asyncio.sleep(0.05)
        finally:
            transport.resume_reading()
        sequences = [(await self.receive(delayed, "state"))["state"]["sequence"] for _ in range(20)]
        self.assertEqual(sequences, list(range(1, 21)))
        await self.send(delayed, "ping", nonce=21)
        self.assertEqual((await self.receive(delayed, "pong"))["nonce"], 21)

    async def test_shutdown_finishes_cleanup_after_disconnect_already_started(self):
        unwinding = asyncio.Event()

        async def slow_monitor(peer):
            try:
                await asyncio.Future()
            finally:
                unwinding.set()
                await asyncio.sleep(0.05)

        with patch.object(self.server, "watch", slow_monitor):
            controller, welcome, _ = await self.join()
            pilot = await self.register(controller)
            await self.send(controller, "disconnect")
            await asyncio.wait_for(unwinding.wait(), 2)
            telemetry = self.server.telemetry
            with patch.object(telemetry.output, "take", return_value=False):
                await self.server.close()
            self.assertEqual(telemetry.stats()["aggregate_pending"], 2)
            with self.assertLogs("ptc.security", level="INFO") as captured:
                telemetry.finalize()
            self.assertEqual(
                sum(json.loads(row.getMessage())["count"] for row in captured.records), 2
            )
            self.assertEqual(telemetry.stats()["aggregate_pending"], 0)

        self.assertFalse(self.server.peers)
        self.assertFalse(self.server.tasks)
        self.assertFalse(self.server.character_leases)
        self.assertEqual(self.server.queued_bytes, 0)
        self.assertNotIn(pilot["id"], self.server.registry.objects)
        ended = [
            row
            for row in self.server.access.events()
            if row["event"] == "simulation_grant_ended" and row["session"] == welcome["session"]
        ]
        self.assertEqual(len(ended), 1)

    async def test_accounting_failure_does_not_publish_unrecorded_admission(self):
        reader, writer = await self.connect()
        with patch.object(self.server.access, "event", side_effect=sqlite3.OperationalError()):
            await self.send((reader, writer), "hello", compatibility=COMPATIBILITY)
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        self.assertEqual(self.server.sessions_allocated, 0)
        self.assertEqual(self.server.queued_bytes, 0)
        self.assertFalse(self.server.registry.avatars)
        self.assertEqual(
            self.server.telemetry.stats()["events"]["storage:identity_store_unavailable:denied"],
            1,
        )
        await self.join()

    async def test_same_character_cannot_acquire_two_active_grants(self):
        owner, first, _ = await self.join()
        await self.register(owner)
        await self.join()  # The AI controller has a different grant target.
        duplicate, second, _ = await self.join()  # The first credential again.
        before = self.server.registry.snapshot()
        await self.send(duplicate, "register", asset="female_pilot")
        self.assertEqual((await self.receive(duplicate, "error"))["code"], "character_in_use")
        self.assertEqual(self.server.registry.snapshot(), before)
        events = self.server.access.events()
        denied = next(
            row
            for row in events
            if row["session"] == second["session"] and row["event"] == "character_access"
        )
        grant = next(
            row
            for row in events
            if row["session"] == first["session"] and row["event"] == "simulation_grant_created"
        )
        self.assertEqual(denied["principal"], grant["principal"])
        self.assertEqual(denied["credential"], grant["credential"])
        self.assertEqual(denied["outcome"], "denied")
        self.assertIsNotNone(grant["grant"])

    async def test_version_mismatch_and_nonfinite_rejected_without_stopping_listener(self):
        for payload, error in (
            (b'{"type":"hello","v":3}', "version_mismatch"),
            (b'{"type":"ping","v":4,"nonce":NaN}', "invalid_message"),
        ):
            pair = await self.connect()
            pair[1].write(HEADER.pack(len(payload)) + payload)
            await pair[1].drain()
            self.assertEqual((await self.receive(pair, "error"))["code"], error)
            self.assertEqual(await asyncio.wait_for(pair[0].read(), 2), b"")
        await self.join()

    async def test_world_mismatch_is_explicit_and_grants_no_session(self):
        peer = await self.connect()
        descriptor = COMPATIBILITY | {"asset_contract": 9}
        await self.send(peer, "hello", compatibility=descriptor)
        error = await self.receive(peer, "error")
        self.assertEqual(error["code"], "world_mismatch")
        self.assertIn("asset_contract", error["detail"])
        self.assertFalse(self.server.peers)

    async def test_changes_late_snapshot_obsolete_grant_and_disconnect_rollback(self):
        left, welcome, initial = await self.join()
        pilot = await self.register(left)
        changed = {"progress": 1, "locked": False}
        self.server.on_change("personnel_door", changed)
        update = await self.receive(left, "changes")
        self.assertEqual(update["objects"][0]["state"], changed)
        same = self.server.registry.revision
        self.server.on_change("personnel_door", changed)
        self.assertEqual(self.server.registry.revision, same)
        right, _, latest = await self.join()
        self.assertEqual(latest["revision"], same)
        self.assertEqual(
            next(row for row in latest["objects"] if row["id"] == "personnel_door")["state"],
            changed,
        )
        self.server.set_group("tow", ("hangar-jeep", "trolley"), welcome["session"])
        assignment = await self.receive(right, "changes")
        await self.receive(left, "changes")
        self.assertEqual(len(assignment["objects"]), 2)
        self.assertEqual({row["authority"] for row in assignment["objects"]}, {welcome["session"]})
        self.assertEqual(len({row["epoch"] for row in assignment["objects"]}), 1)
        await self.send(
            left,
            "update",
            object_id=pilot["id"],
            state=pilot["state"] | {"sequence": 1},
            epoch=0,
            activity="active",
        )
        self.assertEqual((await self.receive(left, "error"))["code"], "obsolete_epoch")
        await self.send(left, "disconnect")
        cleanup = await self.receive(right, "changes")
        removed = await self.receive(right, "removed")
        self.assertEqual(removed["object_id"], pilot["id"])
        self.assertLess(cleanup["revision"], removed["revision"])
        for row in cleanup["objects"]:
            before = next(item for item in assignment["objects"] if item["id"] == row["id"])
            self.assertIsNone(row["authority"])
            self.assertGreater(row["epoch"], before["epoch"])
            self.assertEqual(row["state"]["position"], before["state"]["position"])
        self.assertEqual(set(self.server.registry.objects), set(CATALOG))


class ProcessTests(LocalFixture, unittest.TestCase):
    def test_dedicated_server_uses_no_pki_administration_modules(self):
        with subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import runpy, sys; "
                "runpy.run_path('server.py', run_name='__main__'); "
                "assert not any(name.startswith(('tools.ptc_', 'tools.pki_')) "
                "for name in sys.modules)",
                "--port",
                "0",
                "--tls-config",
                str(self.credentials / "server/tls.json"),
                "--identity-store",
                str(self.credentials / "identity.sqlite3"),
            ],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as process:
            try:
                port = launcher.ready_port(process, 5)
                tls = RuntimeTLS.load(self.credentials / "client/tls.json", server=False)
                with (
                    socket.create_connection(("127.0.0.1", port), timeout=2) as raw,
                    tls.context.wrap_socket(raw, server_hostname=tls.server_name) as client,
                ):
                    client.sendall(encode(message("hello", compatibility=COMPATIBILITY)))
                    self.assertTrue(client.recv(4))
                    self.assertIsNone(process.poll())
                    process.terminate()
                    self.assertEqual(process.wait(5), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def test_launcher_waits_for_the_real_server_and_reaps_both_processes(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "server.py").write_text(f"""
import os, runpy, sys
sys.path.insert(0, {str(ROOT)!r})
open({str(folder / "pid")!r}, "w").write(str(os.getpid()))
runpy.run_path({str(ROOT / "server.py")!r}, run_name="__main__")
""")
            (folder / "client.py").write_text(f"""
import sys
sys.path.insert(0, {str(ROOT)!r})
from distributed.connection import Connection
from distributed.tls import RuntimeTLS
tls = RuntimeTLS.load(sys.argv[4], server=False)
c = Connection("127.0.0.1", int(sys.argv[2]), 3, tls=tls).open()
try:
    open({str(folder / "res")!r}, "w").write(c.avatar)
finally:
    c.close()
""")
            with patch.object(launcher, "ROOT", folder):
                self.assertEqual(launcher.run_single_player(5), 0)
            self.assertTrue((folder / "res").read_text().startswith("avatar:"))
            with self.assertRaises(ProcessLookupError):
                os.kill(int((folder / "pid").read_text()), 0)

    def test_launcher_reports_startup_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "server.py").write_text("raise SystemExit(3)\n")
            with (
                patch.object(launcher, "ROOT", folder),
                self.assertRaisesRegex(RuntimeError, "before readiness"),
            ):
                launcher.run_single_player(5)
