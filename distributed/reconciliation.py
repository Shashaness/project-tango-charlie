"""Bounded client bookkeeping for the origin-only motion response stream."""

import math
from collections import deque

from game.pedestrian import INDOOR, MAX_INPUT_STEPS, STEP, State, animation, step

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


class PedestrianPrediction:
    """Restore and replay exact input steps against an authenticated room sample."""

    def __init__(self):
        self.key = None
        self.state = None
        self.revision = -1
        self.applied = self.applied_tick = self.highest = 0
        self.pending = deque()
        self.accumulator = 0.0
        self.held = False
        self.clip = "Idle"
        self.corrections = self.stalls = 0
        self.max_correction = 0.0

    def reconcile(self, instance, frame, row, space):
        key = (instance, row["id"], frame, row["epoch"], row["control_generation"])
        changed = key != self.key
        if self.key is not None:
            if key[:2] != self.key[:2] or key[3] < self.key[3]:
                return False
            if key[3] == self.key[3] and (key[2] != self.key[2] or key[4] < self.key[4]):
                return False
        if not changed and row["revision"] <= self.revision:
            return False
        acknowledged = row["applied_step"]
        tick = row["applied_tick"]
        if not changed and (
            acknowledged < self.applied
            or acknowledged > self.highest
            or tick < self.applied_tick
            or tick - self.applied_tick < acknowledged - self.applied
        ):
            return False
        canonical = State(tuple(row["position"]), row["yaw"], tuple(row["linear_velocity"]))
        old = self.state
        if changed or row["held"]:
            self.clip = "Idle"
            self.pending.clear()
            self.highest = acknowledged
            self.accumulator = 0.0
        else:
            while self.pending and self.pending[0][0] <= acknowledged:
                self.pending.popleft()
        self.state = canonical
        for _, intent in self.pending:
            self.state = step(self.state, intent, space, INDOOR)
        if not changed and old is not None:
            error = math.dist(old.position, self.state.position)
            if (
                error > 1e-5
                or abs(math.remainder(old.heading - self.state.heading, math.tau)) > 1e-5
            ):
                self.corrections += 1
                self.max_correction = max(self.max_correction, error)
        self.key, self.held = key, row["held"]
        self.revision, self.applied, self.applied_tick = row["revision"], acknowledged, tick
        return True

    def advance(self, dt, intent, space, *, paused=False):
        if self.state is None or self.held or paused:
            self.clip = "Idle"
            self.accumulator = 0.0
            return
        if (
            not (intent.advance or intent.steer or intent.strafe)
            and math.hypot(self.state.velocity[0], self.state.velocity[2]) < 0.005
        ):
            self.clip = "Idle"
            self.accumulator = 0.0
            return
        self.accumulator += min(max(dt, 0), 0.1)
        while self.accumulator + 1e-10 >= STEP:
            if len(self.pending) >= MAX_INPUT_STEPS:
                self.stalls += 1
                self.clip = "Idle"
                self.accumulator = 0.0
                return
            self.highest += 1
            self.pending.append((self.highest, intent))
            before = self.state
            self.state = step(before, intent, space, INDOOR)
            self.clip = animation(before, self.state, intent)
            self.accumulator -= STEP

    def batch(self):
        if self.pending and not self.held:
            return dict(
                control_generation=self.key[-1],
                first_step=self.pending[0][0],
                inputs=[
                    [intent.advance, intent.steer, intent.strafe] for _, intent in self.pending
                ],
            )
        return None
