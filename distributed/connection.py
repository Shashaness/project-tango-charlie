"""Headless client transport with a bounded, latest-state graphical bridge."""

import asyncio
import threading
import time

from .protocol import ProtocolError, encode, message, read_frame
from .world import PILOT_ASSET

UPDATE_PERIOD = 1 / 20


class Connection:
    def __init__(self, host, port, timeout):
        self.host, self.port, self.timeout = host, port, timeout
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._worker, name="PTC network", daemon=True)
        self.world = self.session = self.avatar = self.instance = None
        self.objects = {}
        self.pending = None
        self.failure = None
        self.messages_in = self.messages_out = self.bytes_in = self.bytes_out = 0
        self.published = self.routed = self.ping_count = 0
        self.rtt_sum = 0.0
        self.ping_nonce = self.ping_at = None
        self.started = time.monotonic()

    def open(self):
        self.thread.start()
        if not self.ready.wait(self.timeout):
            self.close()
            raise TimeoutError("Timed out waiting for the server handshake")
        if self.failure is not None:
            error = self.failure
            self.close()
            raise ConnectionError(error)
        return self

    def close(self):
        self.stopping.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=1.5)

    def publish(self, state):
        with self.lock:
            self.pending = state

    def snapshot(self):
        with self.lock:
            return dict(self.objects)

    def _worker(self):
        try:
            asyncio.run(self._run())
        except (OSError, asyncio.TimeoutError, ProtocolError, asyncio.IncompleteReadError) as error:
            if not self.stopping.is_set():
                self.failure = str(error) or "Server connection timed out or closed"
        finally:
            self.ready.set()

    async def _send(self, writer, value):
        frame = encode(value)
        writer.write(frame)
        await asyncio.wait_for(writer.drain(), 2)
        self.messages_out += 1
        self.bytes_out += len(frame)

    async def _read(self, reader, timeout):
        value, size = await asyncio.wait_for(read_frame(reader), timeout)
        self.messages_in += 1
        self.bytes_in += size
        if value["type"] == "error":
            raise ProtocolError(value["detail"], value["code"])
        return value

    def _accept(self, value):
        kind = value["type"]
        with self.lock:
            if kind == "registered":
                row = value["object"]
                if row["id"] in self.objects:
                    raise ProtocolError("Repeated object registration")
                self.objects[row["id"]] = row
            elif kind in {"state", "authority", "removed"}:
                identity = value["object_id"]
                row = self.objects.get(identity)
                if row is None:
                    raise ProtocolError("Server referenced an unknown object")
                if kind == "removed":
                    del self.objects[identity]
                elif kind == "state":
                    self.objects[identity] = row | {"state": value["state"]}
                    self.routed += 1
                elif (row["authority"], row["group"]) != (value["session"], value["group"]):
                    raise ProtocolError("Mismatched authority update")
            elif kind == "pong":
                if value["nonce"] == self.ping_nonce:
                    self.rtt_sum += time.monotonic() - self.ping_at
                    self.ping_count += 1
            else:
                raise ProtocolError("Unexpected server message")

    async def _handshake(self, reader, writer):
        await self._send(writer, message("hello"))
        welcome = await self._read(reader, self.timeout)
        snapshot = await self._read(reader, self.timeout)
        if (welcome["type"], snapshot["type"]) != ("welcome", "snapshot"):
            raise ProtocolError("Expected welcome and initial snapshot")
        self.world, self.session = welcome["world"], welcome["session"]
        self.instance = welcome["world_instance"]
        with self.lock:
            self.objects = {row["id"]: row for row in snapshot["objects"]}
        await self._send(writer, message("register", asset=PILOT_ASSET))
        while self.avatar is None:
            value = await self._read(reader, self.timeout)
            self._accept(value)
            if value["type"] == "authority" and value["session"] == self.session:
                self.avatar = value["object_id"]
        self.ready.set()

    async def _receive(self, reader):
        while True:
            self._accept(await self._read(reader, 10))

    async def _transmit(self, writer):
        next_ping = 0.0
        nonce = 0
        while not self.stopping.is_set():
            with self.lock:
                state, self.pending = self.pending, None
            if state is not None:
                await self._send(writer, message("update", object_id=self.avatar, state=state))
                self.published += 1
            now = time.monotonic()
            if now >= next_ping:
                nonce += 1
                self.ping_nonce, self.ping_at = nonce, now
                await self._send(writer, message("ping", nonce=nonce))
                next_ping = now + 1
            await asyncio.sleep(UPDATE_PERIOD)
        await self._send(writer, message("disconnect"))

    async def _run(self):
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout
        )
        tasks = ()
        try:
            await asyncio.wait_for(self._handshake(reader, writer), self.timeout)
            tasks = (
                asyncio.create_task(self._receive(reader)),
                asyncio.create_task(self._transmit(writer)),
            )
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 1)
            except (OSError, asyncio.TimeoutError):
                pass

    def stats(self):
        return {
            "seconds": round(time.monotonic() - self.started, 3),
            "messages_in": self.messages_in,
            "messages_out": self.messages_out,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "published": self.published,
            "routed": self.routed,
            "ping_samples": self.ping_count,
            "rtt_mean_ms": (
                round(1000 * self.rtt_sum / self.ping_count, 3) if self.ping_count else None
            ),
        }
