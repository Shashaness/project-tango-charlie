"""Bounded client bookkeeping for the origin-only motion response stream."""

from collections import deque

HISTORY_LIMIT = 128
BINDING_FIELDS = ("world_instance", "object_id", "epoch", "session")
ACCEPTED_FIELDS = ("accepted_sequence", "accepted_tick", "revision")


def binding(frame):
    return tuple(frame[key] for key in BINDING_FIELDS)


class PredictionHistory:
    def __init__(self):
        self.sent = deque(maxlen=HISTORY_LIMIT)
        self.highest = 0
        self.accepted = (0, 0, -1)
        self.last_correction = 0
        self.stale = 0
        self.exhausted = 0
        self.peak = 0

    def record(self, state, inputs):
        if len(self.sent) == self.sent.maxlen:
            self.exhausted += 1
        self.highest = state["sequence"]
        self.sent.append((state, inputs))
        self.peak = max(self.peak, len(self.sent))

    def receive(self, frame, expected_binding):
        accepted = tuple(frame[key] for key in ACCEPTED_FIELDS)
        sequence, tick, revision = accepted
        previous_sequence, previous_tick, previous_revision = self.accepted
        submitted = next(
            (row for row, _ in self.sent if row["sequence"] == frame["sequence"]), None
        )
        if (
            binding(frame) != expected_binding
            or frame["sequence"] > self.highest
            or (submitted is not None and submitted["tick"] != frame["tick"])
            or (frame["type"] == "motion_correction" and frame["sequence"] <= self.last_correction)
            or sequence < previous_sequence
            or tick < previous_tick
            or revision < previous_revision
            or (frame["type"] == "motion_ack" and sequence <= previous_sequence)
        ):
            self.stale += 1
            return False
        self.accepted = accepted
        if frame["type"] == "motion_correction":
            self.last_correction = frame["sequence"]
            self.sent.clear()
        else:
            while self.sent and self.sent[0][0]["sequence"] <= sequence:
                self.sent.popleft()
        return True
