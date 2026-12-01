"""Async TCP session coordinator for the initial distributed pilot slice."""

import asyncio
import ipaddress
import json
import logging
import signal
import time
from collections import Counter
from dataclasses import dataclass, field
from uuid import uuid4

from .catalog import check_compatible, load_catalog
from .protocol import CLIENT_TYPES, VERSION, ProtocolError, encode, message, read_frame
from .world import MAX_SESSIONS, Registry

LOG = logging.getLogger(__name__)
IDLE_TIMEOUT = 12


@dataclass
class Peer:
    writer: asyncio.StreamWriter
    slot: int
    identity: str = field(default_factory=lambda: uuid4().hex)
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=128))

    def enqueue(self, frame):
        try:
            self.queue.put_nowait(frame)
        except asyncio.QueueFull:
            self.writer.close()
            return False
        return True


class WorldServer:
    def __init__(self, world):
        self.world = world
        self.instance = uuid4().hex
        self.compatibility, catalog = load_catalog()
        self.registry = Registry(catalog)
        self.peers = {}
        self.tasks = set()
        self.started = time.monotonic()
        self.received = self.sent = self.bytes_in = self.bytes_out = 0
        self.updates = self.forwarded = self.rejected = 0
        self.categories = Counter()
        self.motion = Counter()

    def stats(self):
        return {
            "seconds": round(time.monotonic() - self.started, 3),
            "sessions": len(self.peers),
            "objects": len(self.registry.objects),
            "messages_in": self.received,
            "messages_out": self.sent,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "updates": self.updates,
            "forwarded": self.forwarded,
            "rejected": self.rejected,
            "categories": dict(self.categories),
            "motion": dict(self.motion),
        }

    async def send(self, writer, frame):
        writer.write(frame)
        await asyncio.wait_for(writer.drain(), 3)
        self.sent += 1
        self.bytes_out += len(frame)

    async def reader(self, reader):
        value, size = await asyncio.wait_for(read_frame(reader), IDLE_TIMEOUT)
        self.received += 1
        self.categories["in:" + value["type"]] += 1
        self.bytes_in += size
        return value

    async def writer(self, peer):
        try:
            while True:
                await self.send(peer.writer, await peer.queue.get())
        except (OSError, asyncio.TimeoutError):
            peer.writer.close()

    def broadcast(self, value, exclude=None):
        frame = encode(value)
        copies = sum(
            peer.enqueue(frame) for identity, peer in self.peers.items() if identity != exclude
        )
        self.categories["broadcast:" + value["type"]] += copies
        return copies

    def publish_changes(self, rows):
        if rows:
            self.broadcast(
                message(
                    "changes", objects=[obj.wire() for obj in rows], revision=self.registry.revision
                )
            )

    def set_group(self, group, members, authority=None):
        self.publish_changes(self.registry.set_group(group, members, authority))

    def update_group(self, session, group, epoch, states):
        self.publish_changes(self.registry.update_group(session, group, epoch, states))

    def on_change(self, identity, state):
        self.publish_changes(self.registry.on_change(identity, state))

    def dispatch(self, peer, value):
        kind = value["type"]
        if kind == "register":
            obj = self.registry.register(peer.identity, value["asset"], peer.slot)
            self.broadcast(message("registered", object=obj.wire()))
            self.broadcast(
                message("authority", object_id=obj.identity, session=peer.identity, epoch=obj.epoch)
            )
            LOG.info("Authority session=%s object=%s", peer.identity, obj.identity)
        elif kind == "update":
            identity = value["object_id"]
            obj = self.registry.update(
                peer.identity, identity, value["state"], value["epoch"], value["activity"]
            )
            self.updates += 1
            self.motion[f"{obj.definition['mobility']}:{obj.activity.value}"] += 1
            self.forwarded += self.broadcast(
                message(
                    "state",
                    object_id=identity,
                    state=obj.state,
                    activity=obj.activity.value,
                    epoch=obj.epoch,
                    revision=obj.revision,
                    time_ms=obj.time_ms,
                ),
                exclude=peer.identity,
            )
        elif kind == "ping":
            peer.enqueue(
                encode(message("pong", nonce=value["nonce"], time_ms=int(time.monotonic() * 1000)))
            )
        else:
            raise ProtocolError("Unexpected client message", "unexpected_message")

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        peer = sender = None
        try:
            hello = await self.reader(reader)
            if hello["type"] != "hello":
                raise ProtocolError("Send hello first", "expected_hello")
            check_compatible(self.compatibility, hello["compatibility"])
            slots = {p.slot for p in self.peers.values()}
            slot = next((n for n in range(MAX_SESSIONS) if n not in slots), None)
            if slot is None:
                raise ProtocolError("Demo server is full", "server_full")
            peer = Peer(writer, slot)
            peer.enqueue(
                encode(
                    message(
                        "welcome",
                        world=self.world,
                        world_instance=self.instance,
                        session=peer.identity,
                        compatibility=self.compatibility,
                    )
                )
            )
            # No await between the snapshot and subscribing this peer to delta frames.
            revision, objects = self.registry.snapshot()
            peer.enqueue(encode(message("snapshot", objects=objects, revision=revision)))
            self.peers[peer.identity] = peer
            sender = asyncio.create_task(self.writer(peer))
            LOG.info("Connected session=%s", peer.identity)
            while True:
                value = await self.reader(reader)
                kind = value["type"]
                if kind == "disconnect":
                    break
                try:
                    if kind not in CLIENT_TYPES:
                        raise ProtocolError(
                            "Client cannot send server messages", "unexpected_message"
                        )
                    self.dispatch(peer, value)
                except ProtocolError as error:
                    self.rejected += 1
                    peer.enqueue(encode(message("error", code=error.code, detail=str(error))))
        except ProtocolError as error:
            self.rejected += 1
            if sender is not None:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
            try:
                await self.send(
                    writer, encode(message("error", code=error.code, detail=str(error)))
                )
            except (OSError, asyncio.TimeoutError):
                pass
        except (asyncio.IncompleteReadError, OSError, asyncio.TimeoutError):
            pass
        finally:
            if peer is not None:
                self.peers.pop(peer.identity, None)
                identity, batches = self.registry.remove(peer.identity)
                for rows in batches:
                    self.broadcast(
                        message(
                            "changes",
                            objects=[obj.wire() for obj in rows],
                            revision=rows[0].revision,
                        )
                    )
                if identity:
                    self.broadcast(
                        message("removed", object_id=identity, revision=self.registry.revision)
                    )
                LOG.info("Disconnected session=%s", peer.identity)
            if sender is not None:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 2)
            except (OSError, asyncio.TimeoutError):
                pass
            finally:
                self.tasks.discard(task)

    async def close(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def serve(bind, port, world):
    address = ipaddress.ip_address("127.0.0.1" if bind == "localhost" else bind)
    if not address.is_loopback:
        if (
            not (address.is_private or address.is_link_local)
            or address.is_unspecified
            or address.is_multicast
            or address.is_reserved
        ):
            raise ValueError("Bind to a loopback or a specific private LAN address")
        LOG.warning("Unauthenticated development LAN server. Use only on a trusted LAN.")
    bind = str(address)
    world_server = WorldServer(world)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    listener = await asyncio.start_server(world_server.handle, bind, port)
    actual_port = listener.sockets[0].getsockname()[1]
    print(
        "READY "
        + json.dumps({"port": actual_port, "v": VERSION, "world_instance": world_server.instance}),
        flush=True,
    )
    try:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 5)
            except asyncio.TimeoutError:
                LOG.info("Metrics %s", json.dumps(world_server.stats()))
    finally:
        listener.close()
        await world_server.close()
        await listener.wait_closed()
        LOG.info("Final metrics %s", json.dumps(world_server.stats()))
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
