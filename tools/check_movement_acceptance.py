"""Measure pilot physics and acceptance independently under ordered delivery delays."""

import argparse
import json
import math
import random
from time import perf_counter_ns

from distributed.validation import InvalidMotion
from distributed.world import PILOT_ASSET, Registry
from game.pilot_limits import PILOT_TICK_HZ
from game.player_control import Pilot


class FlatSpace:
    def __init__(self, level):
        self.level = level

    def support(self, feet, ceiling):
        return self.level

    def blocked(self, feet):
        return False


def trial(delay_ms, jitter_ms, interruption_ms):
    """Use a scripted controller plus a deterministic TCP-style ordered receive queue."""
    rng = random.Random(262)
    now = 0.0
    registry = Registry(clock=lambda: now)
    avatar = registry.register("controller", PILOT_ASSET, 0)
    pilot = Pilot(avatar.state["position"], (0, 0, 1))
    space = FlatSpace(pilot.position[1])
    arrivals = []
    delivery = 0
    physics = 0
    for tick in range(1, 601):
        stamp = tick / PILOT_TICK_HZ
        start = perf_counter_ns()
        pilot.update(
            1 / PILOT_TICK_HZ,
            space,
            1 if tick < 415 else 0,
            run=tick > 80,
            jump=tick == 110,
            steer=int(200 < tick < 330),
        )
        physics += perf_counter_ns() - start
        if tick % 6:
            continue
        delay = max(0, delay_ms + rng.uniform(-jitter_ms, jitter_ms)) / 1000
        delivery = max(delivery, stamp + delay, 2 + interruption_ms / 1000 if stamp >= 2 else 0)
        yaw = pilot.heading
        state = {
            "sequence": tick // 6,
            "tick": tick,
            "position": pilot.position.tolist(),
            "orientation": [0, math.sin(yaw / 2), 0, math.cos(yaw / 2)],
            "linear_velocity": pilot.velocity.tolist(),
            "angular_velocity": [0, -math.tau / 3 if 200 < tick < 330 else 0, 0],
            "clip": pilot.clip,
        }
        arrivals.append((delivery, state))

    errors = {}
    validation = 0
    for now, state in arrivals:
        start = perf_counter_ns()
        try:
            registry.update("controller", avatar.identity, state, avatar.epoch, "active")
        except InvalidMotion as error:
            errors[str(error)] = errors.get(str(error), 0) + 1
        validation += perf_counter_ns() - start
    accepted = len(arrivals) - sum(errors.values())
    return {
        "delay_ms": delay_ms,
        "jitter_ms": jitter_ms,
        "interruption_ms": interruption_ms,
        "accepted": accepted,
        "rejected": sum(errors.values()),
        "reasons": errors,
        "accepted_hz": accepted / (arrivals[-1][0] - arrivals[0][0]),
        "physics_mean_us_per_step": physics / 600 / 1000,
        "acceptance_mean_us_per_proposal": validation / len(arrivals) / 1000,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delay-ms", type=int, choices=range(251), default=65)
    parser.add_argument("--jitter-ms", type=int, choices=range(251), default=35)
    parser.add_argument("--interruption-ms", type=int, choices=range(1001), default=180)
    args = parser.parse_args()
    print(json.dumps(trial(args.delay_ms, args.jitter_ms, args.interruption_ms)))


if __name__ == "__main__":
    main()
