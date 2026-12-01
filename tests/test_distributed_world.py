"""Protocol, delegated authority, and process lifecycle tests."""

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from distributed import launcher
from distributed.protocol import HEADER, MAX_PAYLOAD, ProtocolError, encode, message, read_frame
from distributed.server import WorldServer

ROOT = Path(__file__).resolve().parents[1]


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_fragmented_and_coalesced_frames(self):
        left, right = message("hello"), message("ping", nonce=7)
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
            encode({"type": "hello", "v": 4})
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
                encode(message("update", object_id="avatar:one", state=complete | invalid))


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = WorldServer("test")
        self.listener = await asyncio.start_server(self.server.handle, "127.0.0.1", 0)
        self.port = self.listener.sockets[0].getsockname()[1]
        self.clients = []

    async def asyncTearDown(self):
        for _, writer in self.clients:
            writer.close()
            await writer.wait_closed()
        self.listener.close()
        await self.listener.wait_closed()
        await self.server.close()

    async def connect(self):
        pair = await asyncio.open_connection("127.0.0.1", self.port)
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
        await self.send(pair, "hello")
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
        self.assertEqual(empty["objects"], [])
        obj = await self.register(left)
        right, two, snapshot = await self.join()
        self.assertEqual(snapshot["objects"], [obj])
        self.assertNotEqual(one["session"], two["session"])
        self.assertEqual(one["world_instance"], two["world_instance"])
        second = await self.register(right)
        self.assertNotEqual(obj["id"], second["id"])
        await self.receive(left, "registered")
        await self.receive(left, "authority")

        updated = obj["state"] | {"sequence": 1, "tick": 5, "position": [4, 5, 6]}
        await self.send(left, "update", object_id=obj["id"], state=updated)
        routed = await self.receive(right, "state")
        self.assertEqual(routed["state"], updated)
        self.assertEqual(self.server.registry.objects[obj["id"]].state, updated)

        for pair, identity, code in (
            (right, obj["id"], "unauthorized"),
            (left, "unknown", "unknown_object"),
            (left, obj["id"], "stale_update"),
        ):
            await self.send(pair, "update", object_id=identity, state=updated)
            self.assertEqual((await self.receive(pair, "error"))["code"], code)
        self.assertEqual(self.server.updates, 1)
        self.assertEqual(self.server.forwarded, 1)
        self.assertGreater(self.server.bytes_out, 0)
        await self.send(left, "disconnect")
        self.assertEqual((await self.receive(right, "removed"))["object_id"], obj["id"])
        self.assertNotIn(obj["id"], self.server.registry.objects)
        newcomer, three, latest = await self.join()
        self.assertEqual(latest["objects"], [second])
        self.assertNotIn(three["session"], {one["session"], two["session"]})
        await self.send(newcomer, "ping", nonce=42)
        self.assertEqual((await self.receive(newcomer, "pong"))["nonce"], 42)

    async def test_version_mismatch_and_nonfinite_rejected_without_stopping_listener(self):
        for payload, error in (
            (b'{"type":"hello","v":2}', "version_mismatch"),
            (b'{"type":"ping","v":1,"nonce":NaN}', "invalid_message"),
        ):
            pair = await self.connect()
            pair[1].write(HEADER.pack(len(payload)) + payload)
            await pair[1].drain()
            self.assertEqual((await self.receive(pair, "error"))["code"], error)
            self.assertEqual(await asyncio.wait_for(pair[0].read(), 2), b"")
        await self.join()


class ProcessTests(unittest.TestCase):
    def test_dedicated_server_starts_without_site_packages(self):
        with subprocess.Popen(
            [sys.executable, "-S", str(ROOT / "server.py"), "--port", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as process:
            try:
                port = launcher.ready_port(process, 5)
                with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                    client.sendall(encode(message("hello")))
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
c = Connection("127.0.0.1", int(sys.argv[2]), 3).open()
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
