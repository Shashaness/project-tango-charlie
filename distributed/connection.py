"""Headless client transport with a bounded, latest-state graphical bridge."""

import asyncio
import ipaddress
import ssl
import threading
import time
from collections import Counter, deque

from .catalog import PILOT_ASSET, check_compatible, load_catalog
from .protocol import ProtocolError, encode, message, read_frame
from .reconciliation import BINDING_FIELDS, PredictionHistory
from .replica import MotionPublisher, Replica, ServerClock
from .revocation import POLL, LifecycleError
from .tls import HANDSHAKE_TIMEOUT, SHUTDOWN_TIMEOUT, TLSError

UPDATE_PERIOD = 1 / 20


class Connection:
    def __init__(self, host, port, timeout, *, tls, motion=None):
        self.tls = tls
        if tls.environment == "local":
            address = "127.0.0.1" if host == "localhost" else host
            try:
                loopback = ipaddress.ip_address(address).is_loopback
            except ValueError:
                loopback = False
            if not loopback:
                raise TLSError("Local TLS credentials require a loopback endpoint")
            host = address
        self.host, self.port, self.timeout = host, port, timeout
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._worker, name="PTC network", daemon=True)
        self.world = self.session = self.avatar = self.instance = None
        self.motion_inbox = {}
        self.publish_intervals = Counter()
        self.publish_duration = Counter()
        self.last_activity = self.last_publish_at = None
        self.compatibility, catalog = load_catalog()
        self.replica = Replica(catalog)
        self.motion = motion if motion is not None else MotionPublisher()
        self.clock = ServerClock()
        self.server_reference = None
        self.pending = None
        self.prediction = PredictionHistory()
        self.correction = self.resume = None
        self.correction_received = None
        self.correction_apply_ms = 0.0
        self.max_prediction_error_m = 0.0
        self.acknowledgments = self.acknowledgment_bytes = 0
        self.failure = None
        self.messages_in = self.messages_out = self.bytes_in = self.bytes_out = 0
        self.published = self.routed = self.ping_count = 0
        self.rtt_sum = 0.0
        self.motion_rejections = 0
        self.ping_nonce = self.ping_at = None
        self.started = time.monotonic()
        self.transport_ms = self.handshake_ms = None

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

    def publish(self, state, inputs=None):
        with self.lock:
            row = self.replica.objects.get(self.avatar)
            if row is not None and row["authority"] == self.session and self.correction is None:
                self.pending = row["epoch"], state, inputs

    def motion_binding(self):
        row = self.replica.objects.get(self.avatar)
        epoch = row["epoch"] if row is not None and row["authority"] == self.session else None
        return self.instance, self.avatar, epoch, self.session

    def restore_pending(self, restore):
        with self.lock:
            checkpoint = self.correction
            if checkpoint is None:
                return False
            if tuple(checkpoint[key] for key in BINDING_FIELDS) != self.motion_binding():
                self.prediction.stale += 1
                self.correction = None
                return False
            divergence = restore(checkpoint["state"])
            self.resume = message(
                "resume_motion",
                correction=checkpoint["correction"],
                **{key: checkpoint[key] for key in BINDING_FIELDS},
            )
            self.correction_apply_ms = (time.monotonic() - self.correction_received) * 1000
            self.max_prediction_error_m = max(self.max_prediction_error_m, divergence)
            self.correction = None
            return True

    def snapshot(self):
        with self.lock:
            return dict(self.replica.objects)

    def presentation(self):
        with self.lock:
            samples, self.motion_inbox = self.motion_inbox, {}
            return dict(self.replica.objects), samples

    def server_time_ms(self):
        with self.lock:
            now = time.monotonic() * 1000
            if self.server_reference is None:
                return 0
            server, received = self.server_reference
            return self.clock.estimate(now, server + now - received)

    def _worker(self):
        try:
            asyncio.run(self._run())
        except ssl.SSLCertVerificationError as error:
            self.failure = f"TLS peer verification failed: {error.verify_message}"
        except ssl.SSLError:
            self.failure = "TLS handshake or connection rejected; check peer credentials and trust"
        except asyncio.IncompleteReadError:
            if not self.stopping.is_set():
                self.failure = (
                    "Server closed before PTC admission; check client credentials and server logs"
                    if self.handshake_ms is None
                    else "Server closed the game connection"
                )
        except (OSError, asyncio.TimeoutError, ProtocolError, TLSError, LifecycleError) as error:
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
        if value["type"] == "motion_ack":
            self.acknowledgment_bytes += size
        if value["type"] == "error":
            raise ProtocolError(value["detail"], value["code"])
        return value

    def _accept(self, value):
        kind = value["type"]
        with self.lock:
            if kind in {"motion_ack", "motion_correction"}:
                if self.prediction.receive(value, self.motion_binding()):
                    if kind == "motion_ack":
                        self.acknowledgments += 1
                    else:
                        self.motion_rejections += 1
                        self.pending = self.resume = None
                        self.correction = value
                        self.correction_received = time.monotonic()
            elif kind in {"registered", "authority", "state", "removed", "changes"}:
                identity = value.get("object_id")
                previous = self.replica.objects.get(identity)
                self.replica.apply(value)
                if kind == "state":
                    updated = self.replica.objects.get(identity)
                    if updated is not None and updated is not previous:
                        self.routed += 1
                        if updated["lifetime"] == "session_transient":
                            self.motion_inbox.setdefault(identity, deque(maxlen=32)).append(updated)
                elif kind == "removed":
                    self.motion_inbox.pop(identity, None)
                timestamp = value.get("time_ms")
                if kind == "registered":
                    timestamp = value["object"]["time_ms"]
                if timestamp is not None:
                    self.server_reference = timestamp, time.monotonic() * 1000
            elif kind == "pong":
                if value["nonce"] == self.ping_nonce:
                    now = time.monotonic()
                    self.clock.observe(self.ping_at * 1000, now * 1000, value["time_ms"])
                    self.rtt_sum += now - self.ping_at
                    self.ping_count += 1
            else:
                raise ProtocolError("Unexpected server message")

    async def _handshake(self, reader, writer):
        await self._send(writer, message("hello", compatibility=self.compatibility))
        welcome = await self._read(reader, self.timeout)
        snapshot = await self._read(reader, self.timeout)
        if (welcome["type"], snapshot["type"]) != ("welcome", "snapshot"):
            raise ProtocolError("Expected welcome and initial snapshot")
        check_compatible(self.compatibility, welcome["compatibility"])
        self.world, self.session = welcome["world"], welcome["session"]
        self.instance = welcome["world_instance"]
        with self.lock:
            self.replica.initialize(snapshot)
        await self._send(writer, message("register", asset=PILOT_ASSET))
        while self.avatar is None:
            value = await self._read(reader, self.timeout)
            self._accept(value)
            if value["type"] == "authority" and value["session"] == self.session:
                self.avatar = value["object_id"]

    async def _receive(self, reader):
        while True:
            self._accept(await self._read(reader, 10))

    async def _transmit(self, writer):
        next_ping = 0.0
        nonce = 0
        while not self.stopping.is_set():
            with self.lock:
                pending, self.pending = self.pending, None
                current = self.replica.objects.get(self.avatar)
                if current is None or current["authority"] != self.session:
                    raise ProtocolError("Local simulation authority ended")
                current_epoch = current["epoch"]
                resume, self.resume = self.resume, None
                if self.correction is not None:
                    pending = None
            now = time.monotonic()
            if resume is not None and resume["epoch"] == current_epoch:
                await self._send(writer, resume)
            if pending is not None and pending[0] == current_epoch:
                epoch, state, inputs = pending
                activity = self.motion.activity(state, now)
                if activity is not None:
                    with self.lock:
                        sending = self.correction is None and self.resume is None
                        if sending:
                            self.prediction.record(state, inputs)
                    if sending:
                        await self._send_update(writer, state, epoch, activity, now)
            if now >= next_ping:
                nonce += 1
                self.ping_nonce, self.ping_at = nonce, now
                await self._send(writer, message("ping", nonce=nonce))
                next_ping = now + 1
            await asyncio.sleep(UPDATE_PERIOD)
        await self._send(writer, message("disconnect"))

    async def _send_update(self, writer, state, epoch, activity, now):
        await self._send(
            writer,
            message("update", object_id=self.avatar, state=state, epoch=epoch, activity=activity),
        )
        self.published += 1
        if activity == self.last_activity:
            self.publish_intervals[activity] += 1
            self.publish_duration[activity] += now - self.last_publish_at
        self.last_activity, self.last_publish_at = activity, now

    async def _watch_lifecycle(self, credential):
        while True:
            await asyncio.sleep(POLL)
            try:
                self.tls.lifecycle.check(credential)
            except LifecycleError as error:
                self.tls.lifecycle.record_peer_rejection(
                    credential,
                    str(error),
                    session=self.session,
                    world=self.world,
                )
                raise

    async def _run(self):
        start = time.monotonic()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                self.host,
                self.port,
                ssl=self.tls.context,
                server_hostname=self.tls.server_name,
                ssl_handshake_timeout=min(self.timeout, HANDSHAKE_TIMEOUT),
                ssl_shutdown_timeout=SHUTDOWN_TIMEOUT,
            ),
            self.timeout,
        )
        self.transport_ms = (time.monotonic() - start) * 1000
        tasks = ()
        try:
            try:
                credential = self.tls.peer(writer, client=False)
            except LifecycleError as error:
                self.tls.lifecycle.record_peer_rejection(error.credential, str(error))
                raise
            start = time.monotonic()
            await asyncio.wait_for(self._handshake(reader, writer), self.timeout)
            self.handshake_ms = (time.monotonic() - start) * 1000
            self.ready.set()
            tasks = (
                asyncio.create_task(self._receive(reader)),
                asyncio.create_task(self._transmit(writer)),
                asyncio.create_task(self._watch_lifecycle(credential)),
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
                await asyncio.wait_for(writer.wait_closed(), SHUTDOWN_TIMEOUT + 0.5)
            except (OSError, asyncio.TimeoutError):
                pass

    def stats(self):
        return {
            "seconds": round(time.monotonic() - self.started, 3),
            "transport_ms": self.transport_ms,
            "application_handshake_ms": self.handshake_ms,
            "messages_in": self.messages_in,
            "messages_out": self.messages_out,
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "published": self.published,
            "motion_rejections": self.motion_rejections,
            "motion_acknowledgments": self.acknowledgments,
            "motion_ack_bytes": self.acknowledgment_bytes,
            "stale_motion_responses": self.prediction.stale,
            "prediction_history_exhausted": self.prediction.exhausted,
            "prediction_history_entries": len(self.prediction.sent),
            "prediction_history_peak": self.prediction.peak,
            "correction_apply_ms": self.correction_apply_ms,
            "max_prediction_error_m": self.max_prediction_error_m,
            "motion_hz": {
                key: round(count / self.publish_duration[key], 2)
                for key, count in self.publish_intervals.items()
                if self.publish_duration[key] > 0
            },
            "routed": self.routed,
            "ping_samples": self.ping_count,
            "rtt_mean_ms": (
                round(1000 * self.rtt_sum / self.ping_count, 3) if self.ping_count else None
            ),
        }
