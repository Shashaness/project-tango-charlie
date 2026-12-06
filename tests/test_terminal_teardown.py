"""Terminal accounting remains durable across operational telemetry faults."""

import asyncio
import json
import logging
import sqlite3
import tempfile
import unittest
from asyncio.sslproto import _SSLProtocolTransport
from pathlib import Path
from unittest.mock import Mock, patch

import test_distributed_world

from distributed.telemetry import LOG, OperationalSink, QuietRotation
from tools import ptc_local_tls


class TerminalTeardown(unittest.IsolatedAsyncioTestCase):
    async def scenario(self):
        fixture = test_distributed_world.ServerTests()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fixture.credentials = Path(directory.name)
        ptc_local_tls.provision(fixture.credentials, ("CHAR-000", "NPC-001"))
        await fixture.asyncSetUp()
        self.addAsyncCleanup(fixture.asyncTearDown)
        return fixture

    async def test_detached_transport_and_failed_optional_record(self):
        scenario = await self.scenario()
        server = scenario.server
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "terminal.jsonl"
            sink = OperationalSink(QuietRotation(log, delay=True))
            self.addCleanup(LOG.setLevel, LOG.level)
            LOG.setLevel(logging.INFO)
            with patch.object(LOG, "handlers", [sink]):
                try:
                    controller, welcome, _ = await scenario.join()
                    pilot = await scenario.register(controller)
                    observer, observer_welcome, _ = await scenario.join()
                    peer = server.peers[welcome["session"]]
                    await scenario.send(
                        controller,
                        "update",
                        object_id=pilot["id"],
                        epoch=pilot["epoch"],
                        activity="active",
                        state=pilot["state"] | {"sequence": 1, "linear_velocity": [0, 0, 7]},
                    )
                    await scenario.receive(controller, "motion_correction")
                    await scenario.send(observer, "disconnect")
                    async with asyncio.timeout(3):
                        while observer_welcome["session"] in server.peers:
                            await asyncio.sleep(0.01)
                    old = _SSLProtocolTransport(Mock(), Mock())
                    old.close()
                    old.close()
                    original = server.telemetry.write_record

                    def fail_optional(event, reason, *args):
                        if reason == "simulation_grant_ended":
                            raise ValueError("injected optional formatting failure")
                        return original(event, reason, *args)

                    with (
                        patch.object(peer.writer, "get_extra_info", side_effect=old.get_extra_info),
                        patch.object(server.telemetry, "write_record", side_effect=fail_optional),
                    ):
                        await scenario.send(controller, "disconnect")
                        async with asyncio.timeout(3):
                            while server.tasks or scenario.listener.tasks:
                                await asyncio.sleep(0.01)
                    server.telemetry.finalize()
                finally:
                    sink.finish()
                stats = server.telemetry.stats()
            terminal = [
                (row["event"], row["reason"])
                for row in server.access.events()
                if row["session"] == welcome["session"]
                and row["event"] in {"simulation_grant_ended", "session_closed"}
            ]
            self.assertEqual(
                terminal,
                [
                    ("simulation_grant_ended", "session_closed"),
                    ("session_closed", "transport_closed"),
                ],
            )
            self.assertEqual(stats["record_failed_occurrences"], 1)
            self.assertEqual(stats["generated_occurrences"], stats["sink_written_occurrences"] + 1)
            self.assertEqual(stats["sink_pending_occurrences"], 0)
            self.assertEqual(stats["aggregate_pending"], 0)
            self.assertTrue(
                any(
                    row["reason"] == "session_closed" and row["source"] == "127.0.0.1"
                    for row in map(json.loads, log.read_text().splitlines())
                )
            )
            self.assertFalse(server.peers or server.character_leases or server.tasks)
            self.assertEqual(server.queued_bytes, 0)
            self.assertEqual(peer.queued_frames, 0)
            self.assertEqual(scenario.listener.pending, 0)
            self.assertFalse(scenario.listener.tasks)
            self.assertNotIn(pilot["id"], server.registry.objects)

    async def test_terminal_accounting_failure_is_reported_and_grant_removed(self):
        scenario = await self.scenario()
        server = scenario.server
        controller, welcome, _ = await scenario.join()
        pilot = await scenario.register(controller)
        write_event = server.access.event

        def fail_grant(event, *args, **kwargs):
            if event == "simulation_grant_ended":
                raise sqlite3.OperationalError("injected durable write failure")
            return write_event(event, *args, **kwargs)

        emit = server.telemetry.emit

        def fail_optional(event, reason, **kwargs):
            if reason == "session_closed":
                raise RuntimeError("injected optional emission failure")
            return emit(event, reason, **kwargs)

        with (
            patch.object(server.access, "event", side_effect=fail_grant),
            patch.object(server.telemetry, "emit", side_effect=fail_optional),
        ):
            await scenario.send(controller, "disconnect")
            async with asyncio.timeout(3):
                while server.tasks or scenario.listener.tasks:
                    await asyncio.sleep(0.01)
        self.assertEqual(
            server.telemetry.counts["storage", "grant_accounting_unavailable", "denied"], 1
        )
        self.assertEqual(server.telemetry.emission_errors, 1)
        self.assertFalse(server.peers or server.character_leases)
        self.assertNotIn(pilot["id"], server.registry.objects)
        self.assertEqual(
            sum(
                row["event"] == "session_closed" and row["session"] == welcome["session"]
                for row in server.access.events()
            ),
            1,
        )
