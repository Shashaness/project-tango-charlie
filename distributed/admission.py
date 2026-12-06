"""Bound TLS work before SSL using the public accepted-socket asyncio API."""

import asyncio
import logging
import socket
import ssl
from collections import Counter

from .limits import Bucket
from .protocol import MAX_PAYLOAD

LOG = logging.getLogger(__name__)


class Admission:
    def __init__(self, world, address, port, handshake_timeout=None):
        self.world = world
        self.limits = world.limits
        self.tls = world.tls.context
        self.handshake_timeout = handshake_timeout or self.limits.handshake_seconds
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        self.socket = socket.socket(family, socket.SOCK_STREAM)
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.setblocking(False)
            self.socket.bind((address, port))
            self.socket.listen(self.limits.backlog)
        except BaseException:
            self.socket.close()
            raise
        self.sockets = (self.socket,)
        self.pending_by_source = Counter()
        self.pending_sockets = {}
        self.pending = 0
        self.tasks = set()
        self.maximum_pending = self.maximum_managed = 0
        self.rate = Bucket(self.limits.accepts_per_second, self.limits.accepts_per_second)
        self.loop = asyncio.get_running_loop()
        self.acceptor = self.loop.create_task(self.accept())

    def stats(self):
        return dict(
            pending=self.pending,
            managed=len(self.tasks),
            pending_sources=len(self.pending_by_source),
            peak_pending=self.maximum_pending,
            peak_managed=self.maximum_managed,
        )

    async def accept(self):
        while True:
            try:
                accepted, address = await self.loop.sock_accept(self.socket)
            except OSError:
                self.world.telemetry.emit("storage", "socket_accept_failed")
                await asyncio.sleep(0.1)
                continue
            source = address[0]
            reason = None
            if len(self.tasks) >= self.limits.connections:
                reason = "managed_limit"
            elif self.pending >= self.limits.pending:
                reason = "handshake_limit"
            elif self.pending_by_source[source] >= self.limits.source_pending:
                reason = "source_pending_limit"
            elif not self.rate.take():
                reason = "connection_rate"
            if reason:
                accepted.close()
                self.world.telemetry.emit("tcp", reason, source=source)
            else:
                self.pending += 1
                self.pending_by_source[source] += 1
                self.pending_sockets[accepted] = source
                task = self.loop.create_task(self.manage(accepted, source))
                self.tasks.add(task)
                task.add_done_callback(lambda done, sock=accepted: self.finished(done, sock))
                self.maximum_pending = max(self.maximum_pending, self.pending)
                self.maximum_managed = max(self.maximum_managed, len(self.tasks))
                self.world.telemetry.emit("tcp", "accepted", source=source, outcome="allowed")
            # A readily readable listener must yield to established sessions and timers.
            await asyncio.sleep(0)

    def release_pending(self, accepted):
        source = self.pending_sockets.pop(accepted, None)
        if source is None:
            return False
        self.pending -= 1
        self.pending_by_source[source] -= 1
        if not self.pending_by_source[source]:
            del self.pending_by_source[source]
        return True

    def finished(self, task, accepted):
        self.tasks.discard(task)
        if self.release_pending(accepted):
            accepted.close()
        if not task.cancelled() and (error := task.exception()) is not None:
            self.world.telemetry.emit("storage", "connection_task_failed")
            if self.world.telemetry.durable_denials.take():
                LOG.warning(
                    "Connection task failed in accepted socket handling (%s)", type(error).__name__
                )

    async def manage(self, accepted, source):
        reader = asyncio.StreamReader(limit=MAX_PAYLOAD)
        protocol = asyncio.StreamReaderProtocol(reader)
        transport = None
        try:
            try:
                transport, _ = await asyncio.wait_for(
                    self.loop.connect_accepted_socket(
                        lambda: protocol,
                        accepted,
                        ssl=self.tls,
                        ssl_handshake_timeout=self.handshake_timeout + 0.1,
                        ssl_shutdown_timeout=self.limits.shutdown_seconds,
                    ),
                    self.handshake_timeout,
                )
            except asyncio.TimeoutError:
                self.world.telemetry.emit("tls", "handshake_timeout", source=source)
                return
            except ssl.SSLCertVerificationError:
                self.world.telemetry.emit("tls", "certificate_verification_failed", source=source)
                return
            except ssl.SSLError as error:
                reason = (
                    "peer_certificate_missing"
                    if error.reason == "PEER_DID_NOT_RETURN_A_CERTIFICATE"
                    else "handshake_failed"
                )
                self.world.telemetry.emit("tls", reason, source=source)
                return
            except OSError:
                self.world.telemetry.emit("tls", "transport_closed", source=source)
                return
            finally:
                self.release_pending(accepted)
            self.world.telemetry.emit("tls", "handshake_verified", source=source, outcome="allowed")
            transport.set_write_buffer_limits(high=1, low=0)
            writer = asyncio.StreamWriter(transport, protocol, reader, self.loop)
            await self.world.handle(reader, writer)
        finally:
            if transport is None:
                accepted.close()
            else:
                transport.abort()

    def close(self):
        self.acceptor.cancel()
        self.socket.close()

    def abort_clients(self):
        for task in self.tasks:
            task.cancel()

    async def wait_closed(self):
        await asyncio.gather(self.acceptor, *tuple(self.tasks), return_exceptions=True)
