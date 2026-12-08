"""Local projection of server rows, plus publication policy for owned motion."""

import math

from .catalog import PILOT_ASSET, Activity
from .protocol import ProtocolError


class Replica:
    def __init__(self, catalog=None):
        self.catalog = catalog
        self.objects = {}
        self.revision = -1

    def check_row(self, row):
        definition = self.catalog.get(row["id"])
        if definition is not None:
            if any(
                row[key] != definition[key]
                for key in ("asset", "mobility", "replication", "lifetime")
            ):
                raise ProtocolError("Replicated object contradicts local catalog")
            if row.get("stations") != definition.get("stations"):
                raise ProtocolError("Replicated station contradicts local catalog")
        elif not (
            row["id"].startswith("avatar:")
            and row["asset"] == PILOT_ASSET
            and row["lifetime"] == "session_transient"
            and row["mobility"] == "kinetic"
            and row["replication"] == "continuous"
        ):
            raise ProtocolError("Unrecognized replicated object")

    def initialize(self, frame):
        if self.catalog is not None:
            if not self.catalog.keys() <= {row["id"] for row in frame["objects"]}:
                raise ProtocolError("Snapshot misses authored objects")
            for row in frame["objects"]:
                self.check_row(row)
        objects = {row["id"]: row for row in frame["objects"]}
        self.check_occupancy(objects)
        self.revision = frame["revision"]
        self.objects = objects

    @staticmethod
    def check_occupancy(objects):
        for identity, row in objects.items():
            if building := row.get("building"):
                portal = objects.get(building)
                if portal is None or "building_portal" not in portal["capabilities"]:
                    raise ProtocolError("Unknown interior location context")
            relationship = row.get("occupancy")
            if relationship is None:
                continue
            vehicle = objects.get(relationship["object_id"])
            avatar = objects.get(relationship["avatar"])
            if (
                identity not in (relationship["object_id"], relationship["avatar"])
                or vehicle is None
                or avatar is None
                or vehicle is avatar
                or vehicle.get("occupancy") != relationship
                or avatar.get("occupancy") != relationship
                or vehicle["authority"] != relationship["session"]
                or avatar["authority"] is not None
                or avatar["lifetime"] != "session_transient"
                or vehicle["lifetime"] != "world_persistent"
                or vehicle["revision"] != avatar["revision"]
                or relationship["station_id"]
                not in {station["id"] for station in vehicle.get("stations", ())}
            ):
                raise ProtocolError("Invalid atomic occupancy relationship")

    def apply(self, frame):
        kind = frame["type"]
        if kind == "registered":
            row = frame["object"]
            if self.catalog is not None:
                self.check_row(row)
            if (
                len(self.objects) >= 128
                or row["id"] in self.objects
                or row["revision"] <= self.revision
            ):
                raise ProtocolError("Invalid registration revision")
            self.objects[row["id"]] = row
            self.revision = row["revision"]
            return
        if kind == "authority":
            obj = self.objects.get(frame["object_id"])
            if obj is None or (obj["authority"], obj["epoch"]) != (
                frame["session"],
                frame["epoch"],
            ):
                raise ProtocolError("Mismatched authority assignment")
            return
        if frame["revision"] <= self.revision:
            return
        if kind == "changes":
            rows = frame["objects"]
            if self.catalog is not None:
                for row in rows:
                    self.check_row(row)
            if any(
                row["id"] not in self.objects
                or row["revision"] != frame["revision"]
                or row["epoch"] < self.objects[row["id"]]["epoch"]
                for row in rows
            ):
                raise ProtocolError("Invalid atomic registry delta")
            removed = frame.get("removed", ())
            if any(
                key not in self.objects or self.objects[key]["lifetime"] != "session_transient"
                for key in removed
            ):
                raise ProtocolError("Invalid atomic removal")
            objects = self.objects | {row["id"]: row for row in rows}
            for key in removed:
                del objects[key]
            self.check_occupancy(objects)
            self.objects = objects
        else:
            identity = frame["object_id"]
            row = self.objects.get(identity)
            if row is None:
                raise ProtocolError("Server referenced an unknown object")
            if kind == "removed":
                if row.get("occupancy") or (self.catalog is not None and identity in self.catalog):
                    raise ProtocolError("Server attempted to remove an authored object")
                del self.objects[identity]
            else:
                if (
                    row.get("occupancy")
                    or row.get("building")
                    or row["lifetime"] != "session_transient"
                ):
                    raise ProtocolError("Ineligible single-object movement delta")
                if self.catalog is not None and row["replication"] != "continuous":
                    raise ProtocolError("Object does not accept continuous replication")
                if frame["epoch"] != row["epoch"]:
                    raise ProtocolError("State references an unannounced epoch")
                if frame["state"]["sequence"] <= row["state"]["sequence"]:
                    return
                self.objects[identity] = row | {
                    k: frame[k] for k in ("state", "epoch", "activity", "revision", "time_ms")
                }
        self.revision = frame["revision"]


class MotionPublisher:
    def __init__(self, linear_threshold=0.03, angular_threshold=0.03, settle=0.35, refresh=1.0):
        if not all(
            math.isfinite(value) and value > 0
            for value in (linear_threshold, angular_threshold, settle, refresh)
        ):
            raise ValueError("Sleep thresholds and intervals must be positive and finite")
        self.linear_threshold, self.angular_threshold = linear_threshold, angular_threshold
        self.settle, self.refresh = settle, refresh
        self.stationary_since = None
        self.sleeping = False
        self.last_sent = float("-inf")

    def activity(self, state, now):
        moving = (
            math.hypot(*state["linear_velocity"]) >= self.linear_threshold
            or math.hypot(*state["angular_velocity"]) >= self.angular_threshold
            or state["clip"] != "Idle"
        )
        if moving:
            self.stationary_since = None
        elif self.stationary_since is None:
            self.stationary_since = now
        sleeping = self.stationary_since is not None and now - self.stationary_since >= self.settle
        if sleeping and self.sleeping and now - self.last_sent < self.refresh:
            return None
        self.sleeping, self.last_sent = sleeping, now
        return Activity.SLEEPING.value if sleeping else Activity.ACTIVE.value


class ServerClock:
    """Map remote monotonic milliseconds to local monotonic time with midpoint probes."""

    def __init__(self):
        self.offset_ms = None
        self.best_rtt_ms = float("inf")

    def observe(self, sent, received, server_ms):
        rtt = received - sent
        if rtt <= self.best_rtt_ms * 1.25:
            self.best_rtt_ms = min(self.best_rtt_ms, rtt)
            self.offset_ms = (sent + received) / 2 - server_ms

    def estimate(self, local_ms, fallback_server_ms):
        offset = self.offset_ms
        return fallback_server_ms if offset is None else local_ms - offset
