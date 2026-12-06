"""Async TCP session coordinator for the initial distributed pilot slice."""

import asyncio
import ipaddress
import json
import logging
import os
import resource
import signal
import sqlite3
import sys
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from uuid import uuid4

from .access import Denied
from .admission import Admission
from .catalog import check_compatible, load_catalog
from .limits import Ingress, Limits
from .protocol import CLIENT_TYPES, VERSION, ProtocolError, encode, message, read_frame
from .reconciliation import binding
from .revocation import POLL, LifecycleError
from .telemetry import Telemetry
from .tls import Credential, TLSError
from .validation import InvalidMotion
from .world import Registry

LOG = logging.getLogger(__name__)
IDLE_TIMEOUT = 12
CORRECTION_TIMEOUT = 5.0
AIRBORNE_PUBLICATION_TIMEOUT = 5.0
CORRECTION_WINDOW = 10.0
MAX_CORRECTIONS = 6
ACK_BATCH = 4


@dataclass
class Peer:
    writer: asyncio.StreamWriter
    slot: int
    credential: Credential
    character: str | None = None
    grant: str | None = None
    termination: str | None = None
    identity: str = field(default_factory=lambda: uuid4().hex)
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    queued_bytes: int = 0
    queued_frames: int = 0
    announced: bool = False
    correction: dict | None = None
    correction_deadline: float = 0.0
    recovery_waiting: bool = False
    correction_times: deque = field(default_factory=lambda: deque(maxlen=MAX_CORRECTIONS))
    pending_ack: dict | None = None
    ack_count: int = 0
    source: str | None = None


class WorldServer:
    def __init__(self, world, tls, access, limits=None, *, recovery=False, checkpoints=None):
        self.world = world
        self.limits = limits or Limits()
        self.tls = tls
        if access.environment != tls.environment:
            raise ValueError("TLS and identity store environments differ")
        self.access = access
        self.character_leases = {}
        self.instance = uuid4().hex
        self.telemetry = Telemetry(tls.environment, world, self.instance)
        self.queued_bytes = self.peak_queued_bytes = 0
        self.listener = None
        self.compatibility, catalog = load_catalog()
        self.registry = Registry(catalog, recovery=recovery)
        self.checkpoints = checkpoints
        self.checkpoint_transition = False
        self.peers = {}
        self.tasks = set()
        self.started = time.monotonic()
        self.received = self.sent = self.bytes_in = self.bytes_out = 0
        self.updates = self.forwarded = self.rejected = 0
        self.sessions_allocated = 0
        self.categories = Counter()
        self.motion = Counter()
        self.validation_ns = self.validation_attempts = 0
        self.recovery_completed = 0
        self.recovery_max_ms = 0.0

    def stats(self):
        usage = resource.getrusage(resource.RUSAGE_SELF)
        try:
            descriptors = len(os.listdir("/proc/self/fd" if sys.platform == "linux" else "/dev/fd"))
        except OSError:
            descriptors = None
        return {
            "seconds": round(time.monotonic() - self.started, 3),
            "sessions": len(self.peers),
            "validation_ns": self.validation_ns,
            "validation_attempts": self.validation_attempts,
            "recovery_completed": self.recovery_completed,
            "recovery_max_ms": round(self.recovery_max_ms, 3),
            "cpu_seconds": usage.ru_utime + usage.ru_stime,
            "peak_rss_bytes": usage.ru_maxrss * (1024 if sys.platform == "linux" else 1),
            "open_descriptors": descriptors,
            "asyncio_tasks": len(asyncio.all_tasks()),
            "application_tasks": len(self.tasks) + 2 * len(self.peers),
            "queued_frames": sum(peer.queued_frames for peer in self.peers.values()),
            "queued_bytes": self.queued_bytes,
            "peak_queued_bytes": self.peak_queued_bytes,
            "admission": self.listener.stats() if self.listener else {},
            "security": self.telemetry.stats(),
            "sessions_allocated": self.sessions_allocated,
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
            **({"checkpoints": self.checkpoints.stats()} if self.checkpoints is not None else {}),
        }

    def checkpoint(self, *, final=False):
        try:
            self.checkpoints.flush(self, final=final, transition=self.checkpoint_transition)
        except (OSError, sqlite3.Error):
            self.checkpoints.failures += 1
            LOG.exception("Recoverable checkpoint failed")
            if final:
                raise
        finally:
            self.checkpoint_transition = False

    @staticmethod
    def close_writer(writer):
        if not writer.is_closing():
            writer.close()

    async def send(self, writer, frame):
        writer.write(frame)
        await asyncio.wait_for(writer.drain(), self.limits.drain_seconds)
        self.sent += 1
        self.bytes_out += len(frame)

    async def reader(self, reader, ingress=None):
        kwargs = {"maximum": 2048} if ingress is None else {"charge": ingress.charge}
        value, size = await asyncio.wait_for(read_frame(reader, **kwargs), IDLE_TIMEOUT)
        self.received += 1
        self.categories["in:" + value["type"]] += 1
        self.bytes_in += size
        return value

    async def writer(self, peer):
        try:
            while True:
                frame = await peer.queue.get()
                try:
                    self.check_live(peer)
                    await self.send(peer.writer, frame)
                finally:
                    self.release_frame(peer, frame)
        except (Denied, LifecycleError) as error:
            self.terminate_policy(peer, error)
        except asyncio.TimeoutError:
            self.disconnect_resource(peer, "slow_consumer")
        except sqlite3.Error:
            self.telemetry.emit("storage", "identity_store_unavailable", peer=peer)
            self.close_writer(peer.writer)
        except OSError:
            self.close_writer(peer.writer)

    def enqueue(self, peer, frame):
        if peer.writer.is_closing():
            return False
        size = len(frame)
        queued = self.queued_bytes + size
        if (
            peer.queued_frames >= self.limits.queue_frames
            or peer.queued_bytes + size > self.limits.queue_bytes
        ):
            self.disconnect_resource(peer, "peer_queue_limit")
            return False
        if queued > self.limits.global_queue_bytes:
            self.disconnect_resource(peer, "global_queue_limit")
            return False
        peer.queue.put_nowait(frame)
        peer.queued_bytes += size
        peer.queued_frames += 1
        self.queued_bytes = queued
        self.peak_queued_bytes = max(self.peak_queued_bytes, queued)
        return True

    def release_frame(self, peer, frame):
        peer.queue.task_done()
        peer.queued_frames -= 1
        peer.queued_bytes -= len(frame)
        self.queued_bytes -= len(frame)

    def terminate_policy(self, peer, error):
        if peer.termination is None:
            peer.termination = str(error)
            category = "lifecycle" if isinstance(error, LifecycleError) else "access"
            self.telemetry.emit(category, peer.termination, peer=peer)
        self.close_writer(peer.writer)

    def disconnect_resource(self, peer, reason):
        self.telemetry.emit("resource", reason, peer=peer)
        peer.termination = reason
        self.close_writer(peer.writer)

    def broadcast(self, value, exclude=None):
        frame = encode(value)
        copies = sum(
            self.enqueue(peer, frame)
            for identity, peer in self.peers.items()
            if identity != exclude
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

    def account_transition(self, event, error, session=None, object_id=None, epoch=None):
        peer = self.peers.get(session)
        if peer is None:
            self.telemetry.emit("access", error.code, object_id=object_id)
            return
        self.account(
            event,
            "denied",
            error.code,
            peer.credential,
            peer,
            character=peer.character,
            grant=peer.grant,
            object_id=object_id,
            epoch=epoch,
        )

    def set_group(self, group, members, authority=None):
        try:
            rows = self.registry.set_group(group, members, authority)
        except ProtocolError as error:
            self.account_transition("simulation_group_assignment", error, authority)
            raise
        self.publish_changes(rows)

    def update_group(
        self, session, group, epoch, states, *, expected_revision=None, validate_relationships=None
    ):
        try:
            peer = self.peers.get(session)
            if peer is None:
                raise Denied("inactive_group_session")
            self.check_live(peer)
            rows = self.registry.update_group(
                session,
                group,
                epoch,
                states,
                expected_revision=expected_revision,
                validate_relationships=validate_relationships,
            )
        except (ProtocolError, Denied) as error:
            self.account_transition("simulation_group_update", error, session, epoch=epoch)
            raise
        self.publish_changes(rows)

    def on_change(self, identity, state):
        try:
            rows = self.registry.on_change(identity, state)
        except ProtocolError as error:
            self.account_transition("world_transaction", error, object_id=identity)
            raise
        self.publish_changes(rows)

    def account_telemetry(self, *args, **kwargs):
        try:
            self.telemetry.emit(*args, **kwargs)
        except Exception as error:
            self.telemetry.report_failure("account", error)

    def account(self, event, outcome, reason, credential, peer=None, *, source=None, **details):
        if outcome == "denied":
            category = "lifecycle" if event == "credential_lifecycle_denied" else "access"
            self.account_telemetry(
                category,
                reason,
                peer=peer,
                source=source,
                fingerprint=credential.fingerprint,
                object_id=details.get("object_id"),
            )
            if not self.telemetry.durable_denials.take():
                return
        elif event in {"motion_correction", "motion_recovery"}:
            self.account_telemetry(
                "grant", reason, peer=peer, outcome=outcome, object_id=details.get("object_id")
            )
            if not self.telemetry.durable_denials.take():
                return
        self.access.event(
            event,
            outcome,
            reason,
            principal=credential.principal,
            credential=credential.fingerprint,
            session=peer.identity if peer else None,
            world=self.world,
            instance=self.instance,
            **details,
        )

        if event in ("simulation_grant_created", "simulation_grant_ended", "session_closed"):
            category = "session" if event == "session_closed" else "grant"
            self.account_telemetry(
                category, event, peer=peer, outcome="allowed", object_id=details.get("object_id")
            )

    def admit(self, credential, peer=None, *, source=None):
        try:
            return self.access.authorize_world(credential, self.world)
        except Denied as error:
            self.account("world_access", "denied", error.code, credential, peer, source=source)
            raise

    def check_live(self, peer):
        if peer.termination:
            raise Denied(peer.termination)
        self.tls.lifecycle.check(peer.credential)
        if peer.character:
            self.check_control(peer, peer.character)
            self.access.grant_valid(peer.grant)
        else:
            self.admit(peer.credential, peer)
        if (peer.correction is not None or peer.recovery_waiting) and (
            time.monotonic() >= peer.correction_deadline
        ):
            raise Denied("motion_recovery_timeout")
        if peer.character:
            avatar = self.registry.objects.get(self.registry.avatars.get(peer.identity))
            if (
                avatar is not None
                and not avatar.supported
                and time.monotonic() * 1000 - avatar.time_ms >= AIRBORNE_PUBLICATION_TIMEOUT * 1000
            ):
                raise Denied("airborne_publication_timeout")

    async def watch(self, peer):
        try:
            while True:
                await asyncio.sleep(POLL)
                self.check_live(peer)
        except (Denied, LifecycleError) as error:
            self.terminate_policy(peer, error)
        except sqlite3.Error:
            peer.termination = "identity_store_unavailable"
            self.telemetry.emit("storage", peer.termination, peer=peer)
            self.close_writer(peer.writer)

    def check_control(self, peer, target=None):
        character = target
        try:
            character = self.access.authorize_character(peer.credential, self.world, target)
            owner = self.character_leases.get(character)
            if owner not in (None, peer.identity):
                raise Denied("character_in_use")
            return character
        except Denied as error:
            self.account(
                "character_access",
                "denied",
                error.code,
                peer.credential,
                peer,
                character=character or peer.character,
            )
            raise

    def motion_response(self, peer, obj, proposal, kind, **details):
        return message(
            kind,
            world_instance=self.instance,
            object_id=obj.identity,
            epoch=obj.epoch,
            session=peer.identity,
            sequence=proposal["sequence"],
            tick=proposal["tick"],
            accepted_sequence=obj.state["sequence"],
            accepted_tick=obj.state["tick"],
            revision=obj.revision,
            **details,
        )

    def flush_motion_ack(self, peer):
        if peer.pending_ack is not None:
            self.enqueue(peer, encode(peer.pending_ack))
            peer.pending_ack, peer.ack_count = None, 0

    def issue_correction(self, peer, value):
        now = time.monotonic()
        times = peer.correction_times
        while times and times[0] <= now - CORRECTION_WINDOW:
            times.popleft()
        if len(times) >= MAX_CORRECTIONS:
            raise Denied("persistent_invalid_motion")
        obj = self.registry.objects[value["object_id"]]
        correction = self.motion_response(
            peer,
            obj,
            value["state"],
            "motion_correction",
            disposition="rejected",
            correction=uuid4().hex,
            state=obj.state,
        )
        peer.pending_ack, peer.ack_count = None, 0
        peer.correction, peer.correction_deadline = correction, now + CORRECTION_TIMEOUT
        peer.recovery_waiting = False
        times.append(now)
        if self.enqueue(peer, encode(correction)):
            self.account(
                "motion_correction",
                "allowed",
                "checkpoint_sent",
                peer.credential,
                peer,
                character=peer.character,
                grant=peer.grant,
                object_id=obj.identity,
                epoch=obj.epoch,
            )

    def resume_motion(self, peer, value):
        correction = peer.correction
        if (
            correction is None
            or binding(value) != binding(correction)
            or value["correction"] != correction["correction"]
        ):
            self.account_transition(
                "motion_recovery",
                ProtocolError("Obsolete correction", "stale_correction"),
                peer.identity,
                value["object_id"],
                value["epoch"],
            )
            raise ProtocolError("Obsolete motion correction", "stale_correction")
        obj = self.registry.continuous(value["object_id"])
        if obj.authority != peer.identity or obj.epoch != value["epoch"]:
            raise ProtocolError("Obsolete authority epoch", "obsolete_epoch")
        self.account(
            "motion_recovery",
            "allowed",
            "checkpoint_confirmed",
            peer.credential,
            peer,
            character=peer.character,
            grant=peer.grant,
            object_id=obj.identity,
            epoch=obj.epoch,
        )
        peer.correction = None
        peer.recovery_waiting = True

    def dispatch(self, peer, value):
        kind = value["type"]
        if kind == "register":
            character = self.check_control(peer)
            obj = self.registry.register(
                peer.identity, value["asset"], peer.slot, character=character
            )
            peer.character = character
            peer.grant = uuid4().hex
            self.character_leases[character] = peer.identity
            self.account(
                "character_access",
                "allowed",
                "assigned_controller",
                peer.credential,
                peer,
                character=character,
            )
            self.account(
                "simulation_grant_created",
                "allowed",
                "transient_demo_avatar",
                peer.credential,
                peer,
                character=character,
                grant=peer.grant,
                object_id=obj.identity,
                epoch=obj.epoch,
            )
            peer.announced = True
            self.broadcast(message("registered", object=obj.wire()))
            self.broadcast(
                message("authority", object_id=obj.identity, session=peer.identity, epoch=obj.epoch)
            )

        elif kind == "update":
            identity = value["object_id"]
            self.check_control(peer, peer.character)
            if peer.correction is not None:
                # Same-stream updates preceding the resume marker belong to discarded prediction.
                obj = self.registry.continuous(identity)
                if obj.authority != peer.identity:
                    raise ProtocolError("Session lacks simulation authority", "unauthorized")
                if obj.epoch != value["epoch"]:
                    raise ProtocolError("Obsolete authority epoch", "obsolete_epoch")
                self.categories["motion:discarded_in_flight"] += 1
                return
            started = time.perf_counter_ns()
            try:
                obj = self.registry.update(
                    peer.identity, identity, value["state"], value["epoch"], value["activity"]
                )
            finally:
                self.validation_ns += time.perf_counter_ns() - started
                self.validation_attempts += 1
            peer.pending_ack = self.motion_response(
                peer, obj, value["state"], "motion_ack", disposition="accepted"
            )
            peer.ack_count += 1
            if peer.ack_count >= ACK_BATCH or obj.activity == "sleeping":
                self.flush_motion_ack(peer)
            self.updates += 1
            self.registry.remember_location(peer.character, obj)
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
            if peer.recovery_waiting:
                peer.recovery_waiting = False
                self.recovery_completed += 1
                elapsed_ms = (
                    time.monotonic() - peer.correction_deadline + CORRECTION_TIMEOUT
                ) * 1000
                self.recovery_max_ms = max(self.recovery_max_ms, elapsed_ms)
                self.account(
                    "motion_recovery",
                    "allowed",
                    "accepted_after_checkpoint",
                    peer.credential,
                    peer,
                    character=peer.character,
                    grant=peer.grant,
                    object_id=obj.identity,
                    epoch=obj.epoch,
                )
        elif kind == "resume_motion":
            self.resume_motion(peer, value)
        elif kind == "ping":
            self.flush_motion_ack(peer)
            self.enqueue(
                peer,
                encode(message("pong", nonce=value["nonce"], time_ms=int(time.monotonic() * 1000))),
            )
        else:
            raise ProtocolError("Unexpected client message", "unexpected_message")

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        source = (writer.get_extra_info("peername") or (None,))[0]
        credential = peer = sender = monitor = None
        try:
            try:
                credential = self.tls.peer(writer, client=True)
            except LifecycleError as error:
                self.rejected += 1
                self.account(
                    "credential_lifecycle_denied",
                    "denied",
                    str(error),
                    error.credential,
                    source=source,
                )
                return
            except TLSError as error:
                self.rejected += 1
                # Kept as a bounded diagnostic alongside structured operational events.
                self.telemetry.emit(
                    "certificate",
                    "leaf_policy_denied",
                    source=source,
                )
                if self.telemetry.durable_denials.take():
                    LOG.warning("TLS peer rejected: %s", error)
                return
            self.admit(credential, source=source)
            hello = await self.reader(reader)
            if hello["type"] != "hello":
                raise ProtocolError("Send hello first", "expected_hello")
            check_compatible(self.compatibility, hello["compatibility"])
            slots = {p.slot for p in self.peers.values()}
            slot = next((n for n in range(self.limits.sessions) if n not in slots), None)
            if slot is None:
                raise ProtocolError("Demo server is full", "server_full")
            self.tls.lifecycle.check(credential)
            self.admit(credential, source=source)
            peer = Peer(writer, slot, credential, source=source)
            self.enqueue(
                peer,
                encode(
                    message(
                        "welcome",
                        world=self.world,
                        world_instance=self.instance,
                        session=peer.identity,
                        compatibility=self.compatibility,
                    )
                ),
            )
            # No await between the snapshot and subscribing this peer to delta frames.
            revision, objects = self.registry.snapshot()
            self.enqueue(peer, encode(message("snapshot", objects=objects, revision=revision)))
            if peer.writer.is_closing():
                return
            self.account("world_access", "allowed", "explicit_world_grant", credential, peer)
            self.peers[peer.identity] = peer
            self.sessions_allocated += 1
            sender = asyncio.create_task(self.writer(peer))
            monitor = asyncio.create_task(self.watch(peer))

            ingress = Ingress(self.limits)
            while True:
                value = await self.reader(reader, ingress)
                self.check_live(peer)
                kind = value["type"]
                if kind == "disconnect":
                    break
                try:
                    if kind not in CLIENT_TYPES:
                        raise ProtocolError(
                            "Client cannot send server messages", "unexpected_message"
                        )
                    self.dispatch(peer, value)
                except (ProtocolError, Denied) as error:
                    if kind == "update" and isinstance(error, ProtocolError):
                        self.account(
                            "simulation_update",
                            "denied",
                            error.code,
                            credential,
                            peer,
                            character=peer.character,
                            grant=peer.grant,
                            object_id=value["object_id"],
                            epoch=value["epoch"],
                        )
                    self.rejected += 1
                    if isinstance(error, InvalidMotion):
                        self.issue_correction(peer, value)
                        continue
                    if isinstance(error, ProtocolError) and kind != "update":
                        self.telemetry.emit("access", error.code, peer=peer)
                    self.enqueue(peer, encode(message("error", code=error.code, detail=str(error))))
        except (Denied, LifecycleError) as error:
            self.rejected += 1
            reason = str(error)
            if peer is not None:
                peer.termination = reason
            category = "lifecycle" if isinstance(error, LifecycleError) else "access"
            self.telemetry.emit(category, reason, peer=peer, source=source)
            if sender is not None:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
            try:
                await self.send(writer, encode(message("error", code=reason, detail=reason)))
            except (OSError, asyncio.TimeoutError):
                pass
        except sqlite3.Error:
            self.telemetry.emit("storage", "identity_store_unavailable", peer=peer)
        except ProtocolError as error:
            self.rejected += 1
            category = (
                "resource"
                if error.code in ("message_rate", "byte_rate", "server_full")
                else "frame"
            )
            self.telemetry.emit(category, error.code, peer=peer)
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
            # Shutdown may cancel a handler that is already unwinding an ordinary disconnect.
            # Shield cleanup so grant and reservation release can finish.
            cleanup = asyncio.create_task(
                self.close_peer(writer, peer, credential, monitor, sender)
            )
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
                raise
            finally:
                self.tasks.discard(task)

    async def close_peer(self, writer, peer, credential, monitor, sender):
        if monitor is not None:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        if sender is not None:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
        if peer is not None:
            while not peer.queue.empty():
                self.release_frame(peer, peer.queue.get_nowait())
        if peer is not None and self.peers.pop(peer.identity, None):
            obj = self.registry.objects.get(self.registry.avatars.get(peer.identity))
            identity, batches = self.registry.remove(peer.identity)
            if peer.character:
                self.character_leases.pop(peer.character, None)
                if self.checkpoints is not None and peer.character in self.registry.dirty_recovery:
                    self.checkpoint_transition = True
                try:
                    self.account(
                        "simulation_grant_ended",
                        "allowed",
                        peer.termination or "session_closed",
                        credential,
                        peer,
                        character=peer.character,
                        grant=peer.grant,
                        object_id=identity,
                        epoch=obj.epoch if obj else None,
                    )
                except sqlite3.Error:
                    self.account_telemetry("storage", "grant_accounting_unavailable", peer=peer)
            try:
                self.account(
                    "session_closed",
                    "allowed",
                    peer.termination or "transport_closed",
                    credential,
                    peer,
                )
            except sqlite3.Error:
                self.account_telemetry("storage", "session_accounting_unavailable", peer=peer)
            for rows in batches:
                self.broadcast(
                    message(
                        "changes",
                        objects=[obj.wire() for obj in rows],
                        revision=rows[0].revision,
                    )
                )
            if identity and peer.announced:
                self.broadcast(
                    message("removed", object_id=identity, revision=self.registry.revision)
                )

        self.close_writer(writer)
        try:
            await asyncio.wait_for(writer.wait_closed(), self.limits.shutdown_seconds + 0.1)
        except (OSError, asyncio.TimeoutError):
            pass

    async def close(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def listen(world_server, bind, port, *, handshake_timeout=None):
    listener = Admission(world_server, bind, port, handshake_timeout)
    world_server.listener = listener
    return listener


async def serve(
    bind,
    port,
    world,
    tls,
    access,
    limits=None,
    *,
    operational_sink=None,
    recovery=False,
    checkpoints=None,
):
    address = ipaddress.ip_address("127.0.0.1" if bind == "localhost" else bind)
    if not address.is_loopback:
        if tls.environment == "local":
            raise TLSError("Local TLS credentials require a loopback listener")
        if (
            not (address.is_private or address.is_link_local)
            or address.is_unspecified
            or address.is_multicast
            or address.is_reserved
        ):
            raise ValueError("Bind to a loopback or a specific private LAN address")
        LOG.warning("Private LAN development server. Public deployment is prohibited.")
    bind = str(address)
    world_server = WorldServer(
        world, tls, access, limits, recovery=recovery, checkpoints=checkpoints
    )
    if checkpoints is not None:
        checkpoints.load(world_server)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    listener = await listen(world_server, bind, port)
    actual_port = listener.sockets[0].getsockname()[1]
    print(
        "READY "
        + json.dumps({"port": actual_port, "v": VERSION, "world_instance": world_server.instance}),
        flush=True,
    )
    try:
        while not stop.is_set():
            try:
                timeout = 5
                if checkpoints is not None:
                    deadline = min(checkpoints.next_location, checkpoints.next_metrics)
                    timeout = min(timeout, max(0.001, deadline - time.monotonic()))
                await asyncio.wait_for(stop.wait(), timeout)
            except asyncio.TimeoutError:
                if checkpoints is not None:
                    world_server.checkpoint()
                world_server.telemetry.flush()
                LOG.info("Metrics %s", json.dumps(world_server.stats()))
    finally:
        shutdown_start = time.monotonic()
        listener.close()
        await world_server.close()
        listener.abort_clients()
        await listener.wait_closed()
        if checkpoints is not None:
            try:
                world_server.checkpoint(final=True)
            except (OSError, sqlite3.Error) as error:
                checkpoint_error = error
            else:
                checkpoint_error = None
        else:
            checkpoint_error = None
        world_server.telemetry.finalize()
        if operational_sink is not None:
            operational_sink.finish()
        final = world_server.stats()
        final["shutdown_seconds"] = round(time.monotonic() - shutdown_start, 6)
        security = final["security"]
        if security.get("sink_deadline_expired") or any(
            security.get(key, 0)
            for key in (
                "aggregate_abandoned",
                "sink_abandoned",
                "sink_failed",
                "sink_dropped",
                "record_failed_occurrences",
                "emission_errors",
            )
        ):
            # The configured security stream may be the failed destination.
            # Keep the independent diagnostic best-effort and nonblocking.
            from .telemetry import final_diagnostic

            final_diagnostic(final)
        else:
            LOG.info("Final metrics %s", json.dumps(final))
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
        if checkpoint_error is not None:
            raise checkpoint_error
