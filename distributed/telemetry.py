"""Bounded operational security events separate from administrative accounting."""

import json
import logging
import os
import stat
from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock, Thread, get_ident
from time import monotonic

from .limits import Bucket

LOG = logging.getLogger("ptc.security")
FINAL_AGGREGATE_LIMIT = 64
SINK_DRAIN_SECONDS = 0.5

AAA = {
    "tcp": "authentication",
    "tls": "authentication",
    "certificate": "authentication",
    "lifecycle": "authentication",
    "access": "authorization",
    "frame": "authorization",
    "resource": "accounting",
    "session": "accounting",
    "grant": "accounting",
    "storage": "accounting",
}


class Telemetry:
    def __init__(self, environment, world, instance):
        self.context = dict(environment=environment, world=world, world_instance=instance)
        self.counts = Counter()
        self.pending = Counter()
        self.suppressed = 0
        self.individual = self.aggregated = 0
        self.aggregate_abandoned = 0
        self.finalized = False
        self.record_failed = 0
        self.emission_errors = 0
        self.output = Bucket(8, 16)
        self.durable_denials = Bucket(4, 8)

    def emit(
        self,
        event,
        reason,
        *,
        source=None,
        peer=None,
        outcome="denied",
        fingerprint=None,
        object_id=None,
    ):
        key = (event, reason, outcome)
        self.counts[key] += 1
        if self.finalized:
            self.aggregate_abandoned += 1
            return
        if not self.output.take():
            self.pending[key] += 1
            self.suppressed += 1
            return
        suppressed = self.pending.pop(key, 0)
        self.write(
            event,
            reason,
            outcome,
            suppressed + 1 if suppressed else 0,
            source,
            peer,
            fingerprint,
            object_id,
        )

    def flush(self):
        for (event, reason, outcome), count in tuple(self.pending.items()):
            if not self.output.take():
                break
            del self.pending[event, reason, outcome]
            self.write(event, reason, outcome, count)

    def finalize(self):
        if self.finalized:
            return
        self.finalized = True
        for index, ((event, reason, outcome), count) in enumerate(self.pending.items()):
            if index < FINAL_AGGREGATE_LIMIT:
                self.write(event, reason, outcome, count)
            else:
                self.aggregate_abandoned += count
        self.pending.clear()

    def write(self, event, reason, outcome, aggregated, *args):
        try:
            self.write_record(event, reason, outcome, aggregated, *args)
        except Exception as error:
            self.record_failed += aggregated or 1
            self.report_failure("record", error)
        else:
            if aggregated:
                self.aggregated += aggregated
            else:
                self.individual += 1

    def report_failure(self, phase, error):
        self.emission_errors += 1
        if self.emission_errors == 1:
            logging.getLogger(__name__).error(
                "Operational telemetry failed in %s (%s)", phase, type(error).__name__
            )

    def write_record(
        self,
        event,
        reason,
        outcome,
        aggregated,
        source=None,
        peer=None,
        fingerprint=None,
        object_id=None,
    ):
        summary = bool(aggregated)
        if peer is not None and source is None:
            source = peer.source
        if summary:
            # Aggregates can contain activity from multiple unrelated connections.
            source = peer = fingerprint = object_id = None
        LOG.info(
            "%s",
            json.dumps(
                dict(
                    schema_version=1,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    service="ptc-server",
                    aaa=AAA[event],
                    event=event,
                    reason=reason,
                    severity="warning" if outcome == "denied" else "info",
                    outcome=outcome,
                    source=source,
                    credential=peer.credential.fingerprint if peer else fingerprint,
                    issuer=peer.credential.issuer_fingerprint if peer else None,
                    principal=peer.credential.principal if peer else None,
                    session=peer.identity if peer else None,
                    character=peer.character if peer else None,
                    grant=peer.grant if peer else None,
                    object=object_id,
                    count=aggregated or 1,
                    aggregated=summary,
                    **self.context,
                ),
                separators=(",", ":"),
            ),
            extra={"operational_occurrences": aggregated or 1},
        )

    def stats(self):
        result = {
            "events": {":".join(key): count for key, count in self.counts.items()},
            "generated_occurrences": sum(self.counts.values()),
            "individual_occurrences": self.individual,
            "aggregated_occurrences": self.aggregated,
            "suppressed": self.suppressed,
            "aggregate_pending": sum(self.pending.values()),
            "aggregate_abandoned": self.aggregate_abandoned,
            "record_failed_occurrences": self.record_failed,
            "emission_errors": self.emission_errors,
        }
        for handler in LOG.handlers:
            if isinstance(handler, OperationalSink):
                result.update(handler.stats())
        return result


def lifecycle_event(entry, service):
    entry = entry | dict(
        schema_version=1,
        service=service,
        aaa="authentication",
        severity="warning" if entry["outcome"] == "denied" else "info",
        count=1,
        aggregated=False,
    )
    LOG.info(
        "%s",
        json.dumps(entry, separators=(",", ":")),
        extra={"operational_occurrences": 1, "operational_lifecycle": True},
    )


class OperationalSink(logging.Handler):
    """Block only the sink worker when a controlled operational destination stalls."""

    def __init__(self, destination):
        super().__init__()
        self.destination = destination
        self.queue = Queue(maxsize=256)
        self.state = Lock()
        self.finishing = Lock()
        self.closed = False
        self.expired = False
        self.records = Counter()
        self.occurrences = Counter()
        self.lifecycle = 0
        self.drain_seconds = 0.0
        self.worker = Thread(target=self.consume, name="PTC security log", daemon=True)
        self.worker.start()

    def emit(self, record):
        count = getattr(record, "operational_occurrences", 1)
        with self.state:
            self.records["submitted"] += 1
            self.occurrences["submitted"] += count
            if getattr(record, "operational_lifecycle", False):
                self.lifecycle += count
            if self.closed:
                field = "abandoned"
            else:
                try:
                    self.queue.put_nowait((record, count))
                except Full:
                    field = "dropped"
                else:
                    field = "pending"
            self.records[field] += 1
            self.occurrences[field] += count

    def consume(self):
        if isinstance(self.destination, WorkerDestination):
            self.destination.owner = get_ident()
        try:
            while True:
                item = self.queue.get()
                if item is None:
                    return
                record, count = item
                with self.state:
                    if self.expired:
                        return
                try:
                    written = self.destination.handle(record)
                except Exception:
                    written = False
                with self.state:
                    if self.expired:
                        return
                    field = "written" if written else "failed"
                    self.records[field] += 1
                    self.occurrences[field] += count
                    self.records["pending"] -= 1
                    self.occurrences["pending"] -= count
                    if self.closed and self.queue.empty():
                        return
        finally:
            try:
                self.destination.close()
            except Exception:
                # Each successful handle already flushed its record.
                pass

    def stats(self):
        with self.state:
            result = {
                "sink_" + field: self.records[field]
                for field in ("submitted", "written", "failed", "dropped", "abandoned", "pending")
            }
            result.update(
                {
                    "sink_" + field + "_occurrences": self.occurrences[field]
                    for field in (
                        "submitted",
                        "written",
                        "failed",
                        "dropped",
                        "abandoned",
                        "pending",
                    )
                }
            )
            result["sink_lifecycle_occurrences"] = self.lifecycle
            result["sink_deadline_expired"] = self.expired
            result["sink_drain_seconds"] = round(self.drain_seconds, 6)
            return result

    def finish(self, timeout=SINK_DRAIN_SECONDS):
        with self.finishing:
            with self.state:
                if self.closed:
                    return
                self.closed = True
                # One marker wakes an idle consumer. A full queue keeps it awake.
                try:
                    self.queue.put_nowait(None)
                except Full:
                    pass
            started = monotonic()
            self.worker.join(timeout)
            with self.state:
                self.drain_seconds = monotonic() - started
                if self.worker.is_alive():
                    self.expired = True
                    for counter in (self.records, self.occurrences):
                        counter["abandoned"] += counter.pop("pending", 0)
                    while True:
                        try:
                            self.queue.get_nowait()
                        except Empty:
                            break
                    # Wake a consumer that completed its last write just before expiry.
                    self.queue.put_nowait(None)


def configure_operational(path):
    if path is None:
        destination = QuietStream(os.fdopen(os.dup(2), "w", encoding="utf-8"))
    else:
        path = Path(path).expanduser().absolute()
        parent = path.parent.stat()
        if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            raise ValueError("Security log directory must be owner-only")
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError("Security log must be an owner-only regular file")
        finally:
            os.close(fd)
        destination = QuietRotation(path, maxBytes=8 * 1024 * 1024, backupCount=3, delay=True)
    sink = OperationalSink(destination)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    LOG.addHandler(sink)
    return sink


class WorkerDestination:
    """Avoid interpreter logging shutdown waiting for an abandoned worker's I/O."""

    owner = None

    def createLock(self):
        self.lock = nullcontext()

    def acquire(self):
        pass

    def release(self):
        pass

    def flush(self):
        if get_ident() == self.owner:
            super().flush()

    def close(self):
        if get_ident() == self.owner:
            super().close()


class QuietStream(WorkerDestination, logging.StreamHandler):
    def close(self):
        if get_ident() == self.owner:
            try:
                self.stream.close()
            finally:
                super().close()

    def handleError(self, record):
        raise OSError("Operational log stream unavailable")


class QuietRotation(WorkerDestination, RotatingFileHandler):
    def _open(self):
        fd = os.open(
            self.baseFilename, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        return os.fdopen(fd, "a", encoding="utf-8")

    def handleError(self, record):
        raise OSError("Operational log file unavailable")


def final_diagnostic(metrics):
    """Report incomplete delivery without waiting on the operational stream."""
    payload = ("Final metrics " + json.dumps(metrics) + "\n").encode()
    try:
        blocking = os.get_blocking(1)
        os.set_blocking(1, False)
        try:
            os.write(1, payload)
        finally:
            os.set_blocking(1, blocking)
    except OSError:
        pass
