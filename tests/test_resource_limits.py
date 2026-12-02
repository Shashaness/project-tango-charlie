"""Defensive resource invariants with bounded disposable fixtures."""

import asyncio
import json
import re
import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from xml.etree import ElementTree

from distributed.limits import Ingress, Limits
from distributed.protocol import HEADER, ProtocolError, encode, message, read_frame
from distributed.server import Peer, WorldServer
from distributed.telemetry import Telemetry
from distributed.tls import Credential


class ParserLimits(unittest.IsolatedAsyncioTestCase):
    async def read(self, payload):
        reader = asyncio.StreamReader()
        reader.feed_data(HEADER.pack(len(payload)) + payload)
        reader.feed_eof()
        return await read_frame(reader)

    async def test_bounded_input_and_escaped_string(self):
        payload = encode(message("error", code="fixture", detail='{"quote": "\\"}'))
        self.assertEqual((await self.read(payload[4:]))[0]["code"], "fixture")
        for payload in (
            b"[" * 17 + b"0" + b"]" * 17,
            b'{"type":"ping","v":2,"nonce":' + b"1" * 33 + b"}",
            b'{"type":"ping","v":2,"nonce":1e900}',
            b'{"type":"ping","v":2,"nonce":0,"nonce":1}',
            b'{"type":"error","v":2,"code":"fixture","detail":"\xff"}',
            b'{"type":"error","v":2,"code":"fixture","detail":"' + b"a" * 257 + b'"}',
        ):
            with self.subTest(size=len(payload)), self.assertRaises(ProtocolError):
                await self.read(payload)

    async def test_header_limit_and_budget_checked_before_body(self):
        reader = asyncio.StreamReader()
        reader.feed_data(HEADER.pack(65537))
        with self.assertRaisesRegex(ProtocolError, "frame length"):
            await read_frame(reader)
        reader.feed_data(HEADER.pack(12))
        charge = Mock(side_effect=ProtocolError("Budget", "byte_rate"))
        with self.assertRaisesRegex(ProtocolError, "Budget"):
            await read_frame(reader, charge=charge)
        charge.assert_called_once_with(16)


class BudgetTests(unittest.TestCase):
    def test_message_and_byte_limits_and_refill(self):
        limits = replace(Limits(), message_burst=2, byte_burst=65540, bytes_per_second=65540)
        with patch("distributed.limits.time.monotonic", return_value=0) as clock:
            ingress = Ingress(limits)
            ingress.charge(16)
            ingress.charge(16)
            with self.assertRaises(ProtocolError) as fault:
                ingress.charge(16)
            self.assertEqual(fault.exception.code, "message_rate")
            clock.return_value = 1
            ingress.charge(65540)
            with self.assertRaises(ProtocolError) as fault:
                ingress.charge(16)
            self.assertEqual(fault.exception.code, "byte_rate")
            clock.return_value = 2
            ingress.charge(16)

    def test_queue_reserves_inflight_and_bounds_fanout(self):
        server = WorldServer.__new__(WorldServer)
        server.limits = replace(
            Limits(), queue_frames=2, queue_bytes=65540, global_queue_bytes=65540
        )
        server.queued_bytes = server.peak_queued_bytes = 0
        server.telemetry = Telemetry("local", "test", "instance")
        credential = Credential("f" * 64, "issuer", "a" * 64, "principal")
        left = Peer(Mock(), 0, credential)
        right = Peer(Mock(), 1, credential)
        for peer in (left, right):
            peer.writer.is_closing.return_value = False
            peer.writer.get_extra_info.return_value = ("127.0.0.1", 1)
        frame = b"x" * 40000
        self.assertTrue(server.enqueue(left, frame))
        self.assertEqual(left.queue.get_nowait(), frame)
        self.assertEqual(server.queued_bytes, 40000)
        self.assertFalse(server.enqueue(right, frame))
        right.writer.close.assert_called_once()
        server.release_frame(left, frame)
        self.assertEqual(server.queued_bytes, 0)
        self.assertEqual(left.queued_frames, 0)
        self.assertEqual(server.peak_queued_bytes, 40000)

    def test_operational_aggregation_preserves_counts_without_claimed_identity(self):
        with patch("distributed.limits.time.monotonic", return_value=0):
            telemetry = Telemetry("development", "test", "instance")
            with self.assertLogs("ptc.security", level="INFO") as logs:
                for _ in range(24):
                    telemetry.emit("tls", "handshake_failed", source="127.0.0.1")
                telemetry.output.tokens = 1
                telemetry.flush()
        events = [json.loads(raw.split(":", 2)[2]) for raw in logs.output]
        self.assertEqual(sum(row["count"] for row in events), 24)
        self.assertEqual(telemetry.stats()["suppressed"], 8)
        self.assertTrue(events[-1]["aggregated"])
        self.assertIsNone(events[-1]["source"])
        self.assertTrue(
            all(row["credential"] is None and row["principal"] is None for row in events)
        )


class BackpressureTests(unittest.IsolatedAsyncioTestCase):
    async def test_stalled_drain_disconnects_and_releases_inflight(self):
        server = WorldServer.__new__(WorldServer)
        server.limits = Limits()
        server.queued_bytes = server.peak_queued_bytes = 0
        server.telemetry = Telemetry("local", "test", "instance")
        server.check_live = Mock()
        server.send = AsyncMock(side_effect=asyncio.TimeoutError)
        peer = Peer(Mock(), 0, Credential("f" * 64, "issuer", "a" * 64, "principal"))
        peer.writer.is_closing.return_value = False
        peer.writer.get_extra_info.return_value = ("127.0.0.1", 1)
        self.assertTrue(server.enqueue(peer, b"fixture"))
        await server.writer(peer)
        self.assertEqual(peer.termination, "slow_consumer")
        self.assertEqual(server.queued_bytes, 0)
        peer.writer.close.assert_called_once()


class MonitoringExamplesTests(unittest.TestCase):
    def test_wazuh_examples_xml_and_candidate_matches(self):
        directory = Path(__file__).resolve().parents[1] / "examples/wazuh"
        local = ElementTree.parse(directory / "ptc-localfile.xml")
        self.assertEqual(local.findtext("./localfile/log_format"), "json")
        rules = ElementTree.parse(directory / "ptc-rules.xml")
        resource = rules.find("./rule[@id='110516']/field")
        self.assertIsNotNone(resource)
        self.assertIn("^peer_queue_limit$", resource.text)
        telemetry = Telemetry("development", "test", "instance")
        with self.assertLogs("ptc.security", level="INFO") as output:
            telemetry.emit("resource", "peer_queue_limit")
            telemetry.emit("tls", "handshake_verified", outcome="allowed")
        matching, ordinary = (json.loads(entry.split(":", 2)[2]) for entry in output.output)
        self.assertIsNotNone(re.search(resource.text, matching[resource.attrib["name"]]))
        self.assertIsNone(re.search(resource.text, ordinary[resource.attrib["name"]]))
        ids = [row.attrib["id"] for row in rules.findall("./rule")]
        self.assertEqual(len(ids), len(set(ids)))


class StoreFailureTests(unittest.TestCase):
    def test_accounting_rejects_a_store_above_quota(self):
        from distributed.access import AccessStore

        db = Mock()
        db.execute.return_value.fetchone.side_effect = [(4096,), (17000,)]
        with self.assertRaisesRegex(sqlite3.OperationalError, "quota"):
            AccessStore.write_event(db, "{}")
        self.assertEqual(db.execute.call_count, 2)
