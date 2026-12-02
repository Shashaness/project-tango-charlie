"""Bounded operational security events separate from administrative accounting."""

import json
import logging
import os
import stat
from collections import Counter
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from queue import Full, Queue
from threading import Thread

from .limits import Bucket

LOG = logging.getLogger("ptc.security")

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

    def write(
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
            source = (peer.writer.get_extra_info("peername") or (None,))[0]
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
        )

    def stats(self):
        return {
            "events": {":".join(key): count for key, count in self.counts.items()},
            "suppressed": self.suppressed,
            "aggregate_pending": sum(self.pending.values()),
            "sink_dropped": sum(getattr(handler, "dropped", 0) for handler in LOG.handlers),
            "sink_failed": sum(getattr(handler, "failed", 0) for handler in LOG.handlers),
        }


def lifecycle_event(entry, service):
    entry = entry | dict(
        schema_version=1,
        service=service,
        aaa="authentication",
        severity="warning" if entry["outcome"] == "denied" else "info",
        count=1,
        aggregated=False,
    )
    LOG.info("%s", json.dumps(entry, separators=(",", ":")))


class OperationalSink(logging.Handler):
    """Block only the sink worker when a controlled operational destination stalls."""

    def __init__(self, destination):
        super().__init__()
        self.destination = destination
        self.queue = Queue(maxsize=256)
        self.dropped = 0
        self.failed = 0
        self.worker = Thread(target=self.consume, name="PTC security log", daemon=True)
        self.worker.start()

    def emit(self, record):
        try:
            self.queue.put_nowait(record)
        except Full:
            self.dropped += 1

    def consume(self):
        while True:
            record = self.queue.get()
            if record is None:
                self.destination.close()
                return
            try:
                self.destination.handle(record)
            except OSError:
                self.failed += 1

    def finish(self):
        try:
            self.queue.put(None, timeout=0.1)
        except Full:
            return
        self.worker.join(timeout=0.4)


def configure_operational(path):
    if path is None:
        destination = QuietStream()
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
        destination = QuietRotation(path, maxBytes=8 * 1024 * 1024, backupCount=3)
    sink = OperationalSink(destination)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    LOG.addHandler(sink)
    return sink


class QuietStream(logging.StreamHandler):
    def handleError(self, record):
        raise OSError("Operational log stream unavailable")


class QuietRotation(RotatingFileHandler):
    def _open(self):
        fd = os.open(
            self.baseFilename, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600
        )
        return os.fdopen(fd, "a", encoding="utf-8")

    def handleError(self, record):
        raise OSError("Operational log file unavailable")
