"""Deterministic ordered impairment probe using the Pilot and registry."""

import argparse
import json
import math
import random
from collections import deque

import numpy as np

from distributed.reconciliation import PredictionHistory
from distributed.validation import InvalidMotion
from distributed.world import PILOT_ASSET, Registry
from game.pilot_limits import PILOT_TICK_HZ
from game.player_control import Pilot

PROFILES = ((0, 0, 0), (65, 35, 180), (120, 55, 240), (65, 35, 800))


class ProjectedSpace:
    """Adapter for the actual controller over the authored collision export."""

    def __init__(self, registry):
        self.collision = registry.collision
        self.state_of = registry.collision_state
        self.ground = self

    def terrain(self, feet):
        return self.collision.floor(feet)

    def normal(self, feet):
        dx, dz = self.collision.gradient(feet)
        return np.array((-dx, 1, -dz)) / math.sqrt(1 + dx * dx + dz * dz)

    def support(self, feet, ceiling):
        boxes = self.collision.candidates(feet, feet, self.state_of)
        return self.collision.support((feet[0], ceiling, feet[2]), self.terrain(feet), boxes)

    def blocked(self, feet):
        boxes = self.collision.candidates(feet, feet, self.state_of)
        return not self.collision.contains(feet) or self.collision.swept(feet, feet, boxes)


class OrderedDelivery:
    def __init__(self, rng, delay, jitter):
        self.rng, self.delay, self.jitter = rng, delay, jitter
        self.queue = deque()
        self.tail = 0.0

    def send(self, now, payload, hold_until=0.0):
        delay = max(0, self.delay + self.rng.uniform(-self.jitter, self.jitter))
        self.tail = max(self.tail, hold_until, now + delay / 1000)
        self.queue.append((self.tail, payload))

    def ready(self, now):
        while self.queue and self.queue[0][0] <= now:
            yield self.queue.popleft()[1]


def trial(delay, jitter, hold):
    now = 0.0
    registry = Registry(clock=lambda: now)
    obj = registry.register("pilot", PILOT_ASSET, 0)
    pilot = Pilot(obj.state["position"], (0, 0, 1))
    space = ProjectedSpace(registry)
    uplink = OrderedDelivery(random.Random(262), delay, jitter)
    downlink = OrderedDelivery(random.Random(263), delay, jitter)
    history = PredictionHistory()
    scope = dict(world_instance="fixture", object_id=obj.identity, epoch=obj.epoch, session="pilot")
    scope_tuple = tuple(scope.values())
    accepted = rejected = discarded = pending_ack = sequence = 0
    correcting = False
    last_resume = last_rejection = None
    correction_latency, recovery_time, divergence = [], [], []
    rejection_reasons = {}

    for wall_tick in range(1, 841):
        now = wall_tick / PILOT_TICK_HZ
        for response in downlink.ready(now):
            if not history.receive(response, scope_tuple):
                continue
            if response["type"] == "motion_correction":
                state = response["state"]
                distance = math.dist(pilot.position, state["position"])
                q = state["orientation"]
                heading = 2 * math.atan2(q[1], q[3])
                pilot.restore_checkpoint(
                    state["position"],
                    (math.sin(heading), 0, math.cos(heading)),
                    state["linear_velocity"],
                    state["tick"],
                    state["clip"],
                    space,
                )
                uplink.send(now, None)
                correction_latency.append(now - last_rejection)
                divergence.append(distance)

        for proposal in uplink.ready(now):
            if proposal is None:
                correcting = False
                last_resume = now
                continue
            if correcting:
                discarded += 1
                continue
            before = registry.revision, obj.state, obj.motion_budget
            try:
                registry.update("pilot", obj.identity, proposal, obj.epoch, "active")
            except InvalidMotion as error:
                reason = str(error)
                rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1
                assert (registry.revision, obj.state, obj.motion_budget) == before
                correcting = True
                rejected += 1
                last_rejection = now
                pending_ack = 0
                kind = "motion_correction"
            else:
                accepted += 1
                pending_ack += 1
                if last_resume is not None:
                    recovery_time.append(now - last_rejection)
                    last_resume = None
                if pending_ack < 4:
                    continue
                pending_ack = 0
                kind = "motion_ack"
            downlink.send(
                now,
                scope
                | dict(
                    type=kind,
                    state=obj.state,
                    sequence=proposal["sequence"],
                    tick=proposal["tick"],
                    accepted_sequence=obj.state["sequence"],
                    accepted_tick=obj.state["tick"],
                    revision=obj.revision,
                ),
            )

        dt = 1 / PILOT_TICK_HZ
        steer = int(200 < wall_tick < 390)
        controls = (1 if wall_tick < 730 else 0, wall_tick > 80, wall_tick == 110)
        pilot.update(dt, space, *controls, steer=steer)
        if wall_tick % 6:
            continue
        sequence += 1
        yaw = pilot.heading
        proposal = dict(
            sequence=sequence,
            tick=round(pilot.elapsed * PILOT_TICK_HZ),
            position=pilot.position.tolist(),
            orientation=[0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
            linear_velocity=pilot.velocity.tolist(),
            angular_velocity=[0, -math.tau / 3 * steer, 0],
            clip=pilot.clip,
        )
        history.record(proposal, (*controls, steer))
        uplink.send(now, proposal, 2 + hold / 1000 if now >= 2 else 0.0)
    return dict(
        delay_ms=delay,
        jitter_ms=jitter,
        hold_ms=hold,
        accepted=accepted,
        rejected=rejected,
        discarded=discarded,
        correction_latency_ms=[round(x * 1000, 2) for x in correction_latency],
        recovery_ms=[round(x * 1000, 2) for x in recovery_time],
        max_divergence_m=round(max(divergence, default=0), 3),
        synchronized=not correcting and len(recovery_time) == rejected,
        history_exhausted=history.exhausted,
        rejection_reasons=rejection_reasons,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    for profile in PROFILES:
        print(json.dumps(trial(*profile)))


if __name__ == "__main__":
    main()
