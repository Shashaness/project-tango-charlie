"""Bounded network admission, ingress and replication budgets."""

import json
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .protocol import ProtocolError


@dataclass(frozen=True)
class Limits:
    sessions: int = 16
    pending: int = 16
    connections: int = 32
    source_pending: int = 4
    backlog: int = 32
    handshake_seconds: int = 5
    shutdown_seconds: int = 1
    accepts_per_second: int = 64
    messages_per_second: int = 40
    message_burst: int = 80
    bytes_per_second: int = 128 * 1024
    byte_burst: int = 256 * 1024
    queue_frames: int = 128
    queue_bytes: int = 1024 * 1024
    global_queue_bytes: int = 16 * 1024 * 1024
    drain_seconds: int = 3

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or not 1 <= value <= field.default:
                raise ValueError(f"{field.name} must be between 1 and {field.default}")
        if (
            self.sessions > self.connections
            or self.pending > self.connections
            or self.source_pending > self.pending
            or self.queue_bytes > self.global_queue_bytes
            or self.queue_frames < 2
            or self.byte_burst < 65540
            or self.queue_bytes < 65540
        ):
            raise ValueError("Inconsistent connection, frame, or queue budgets")

    @classmethod
    def load(cls, path):
        if path is None:
            return cls()
        with Path(path).open("rb") as stream:
            data = stream.read(8193)
        if len(data) > 8192:
            raise ValueError("Limits configuration is too large")
        values = json.loads(data)
        if not isinstance(values, dict) or values.keys() - asdict(cls()).keys():
            raise ValueError("Unrecognized network limit")
        return cls(**values)


class Bucket:
    def __init__(self, rate, capacity):
        self.rate = rate
        self.capacity = capacity
        self.tokens = capacity
        self.updated = time.monotonic()

    def take(self, amount=1):
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        if self.tokens < amount:
            return False
        self.tokens -= amount
        return True


class Ingress:
    def __init__(self, limits):
        self.messages = Bucket(limits.messages_per_second, limits.message_burst)
        self.bytes = Bucket(limits.bytes_per_second, limits.byte_burst)

    def charge(self, size):
        if not self.messages.take():
            raise ProtocolError("Incoming message budget exceeded", "message_rate")
        if not self.bytes.take(size):
            raise ProtocolError("Incoming byte budget exceeded", "byte_rate")
