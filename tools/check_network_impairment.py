"""Deterministic ordered-delivery probe. Models TCP wait, without loss or retransmission."""

import argparse
import json
import math
import random

from distributed.interpolation import MotionHistory
from distributed.world import initial_motion


def trial(delay_ms, jitter_ms, interpolation_ms):
    rng = random.Random(262)
    upcoming = []
    delivery = 0
    speed = 3 / 1000  # meters per millisecond
    for stamp in range(0, 4501, 50):
        delivery = max(delivery, stamp + max(0, delay_ms + rng.uniform(-jitter_ms, jitter_ms)))
        upcoming.append(
            (
                delivery,
                {
                    "revision": stamp + 1,
                    "epoch": 1,
                    "time_ms": stamp,
                    "state": initial_motion([stamp * speed, 0, 0], [0, 0, 0, 1]),
                },
            )
        )
    history = MotionHistory(interpolation_ms)
    errors = []
    cursor = held = 0
    for now in range(0, 4250, 10):
        while cursor < len(upcoming) and upcoming[cursor][0] <= now:
            history.append(upcoming[cursor][1])
            cursor += 1
        if now >= 500:
            target = now - interpolation_ms
            displayed = history.sample(now)["position"][0]
            errors.append(abs(displayed - target * speed))
            held += target > history.samples[-1]["time_ms"]
    return {
        "one_way_ms": delay_ms,
        "jitter_ms": jitter_ms,
        "interpolation_ms": interpolation_ms,
        "frames": len(errors),
        "held_frames": held,
        "mean_error_m": sum(errors) / len(errors),
        "max_error_m": max(errors),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delay-ms", type=float, nargs="+", default=[0, 50, 100])
    parser.add_argument("--jitter-ms", type=float, default=0)
    parser.add_argument("--interpolation-ms", type=float, default=100)
    args = parser.parse_args()
    if not all(math.isfinite(d) and 0 <= d <= 250 for d in [args.jitter_ms, *args.delay_ms]):
        parser.error("Expected finite delay and jitter between 0 and 250 ms")
    for delay in args.delay_ms:
        print(json.dumps(trial(delay, args.jitter_ms, args.interpolation_ms)))


if __name__ == "__main__":
    main()
