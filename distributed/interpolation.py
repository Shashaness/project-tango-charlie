"""Client-only remote presentation on the server's timeline."""

import math
from collections import deque

from engine.quaternion import slerp
from game.spatial import REGIONAL


class MotionHistory:
    def __init__(self, delay_ms=100, capacity=32, snap_distance=4.0):
        if not math.isfinite(delay_ms) or not 0 <= delay_ms <= 1000 or capacity < 2:
            raise ValueError("Expected 0–1000 ms interpolation and at least two slots")
        self.delay_ms = delay_ms
        self.samples = deque(maxlen=capacity)
        self.snap_distance = snap_distance

    def append(self, row):
        if self.samples:
            previous = self.samples[-1]
            if row["epoch"] < previous["epoch"]:
                return
            if row["epoch"] == previous["epoch"] and (
                row["revision"] <= previous["revision"]
                or row.get("frame_id", REGIONAL) != previous.get("frame_id", REGIONAL)
            ):
                return
            if (
                row["epoch"] != previous["epoch"]
                or math.dist(row["state"]["position"], previous["state"]["position"])
                > self.snap_distance
            ):
                self.samples.clear()
            elif row["time_ms"] <= previous["time_ms"]:
                if row["time_ms"] == previous["time_ms"]:
                    self.samples.pop()
                else:
                    self.samples.clear()
        self.samples.append(row)

    def sample(self, server_time_ms):
        target = server_time_ms - self.delay_ms
        earlier = self.samples[0]
        if target <= earlier["time_ms"]:
            return earlier["state"]
        for later in tuple(self.samples)[1:]:
            if target <= later["time_ms"]:
                a, b = earlier["state"], later["state"]
                fraction = (target - earlier["time_ms"]) / (later["time_ms"] - earlier["time_ms"])
                sample = a | {
                    "position": [
                        x + (y - x) * fraction
                        for x, y in zip(a["position"], b["position"], strict=True)
                    ],
                    "orientation": slerp(a["orientation"], b["orientation"], fraction).tolist(),
                    "tick": a["tick"] + (b["tick"] - a["tick"]) * fraction,
                }
                if "wheel_spin" in a:
                    sample["wheel_spin"] = [
                        (x + math.remainder(y - x, math.tau) * fraction) % math.tau
                        for x, y in zip(a["wheel_spin"], b["wheel_spin"], strict=True)
                    ]
                    sample["wheel_heights"] = [
                        x + (y - x) * fraction
                        for x, y in zip(a["wheel_heights"], b["wheel_heights"], strict=True)
                    ]
                    sample["steering"] = a["steering"] + (b["steering"] - a["steering"]) * fraction
                return sample
            earlier = later
        return earlier["state"]
