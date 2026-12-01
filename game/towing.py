"""Fixed-step magnetic capture and independent tandem-axle trailer poses."""

import math
from enum import Enum

import numpy as np

from game.collision import Box, mutual_contact, obstacle_contact, pose_samples, sample_count
from game.player_control import segment_box_distance_squared
from game.world_manifest import object_fields, require, vector


class CouplingState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    ACQUIRING = "ACQUIRING"
    LATCHED = "LATCHED"


def basis(heading, pitch, roll):
    forward = np.array((math.sin(heading), math.tan(pitch), math.cos(heading)))
    forward /= np.linalg.norm(forward)
    side = np.array((math.cos(heading), math.tan(roll), -math.sin(heading)))
    side -= forward * (side @ forward)
    side /= np.linalg.norm(side)
    return np.column_stack((side, np.cross(forward, side), forward))


class Towable:
    def __init__(self, identity, placement, proxies, wheels):
        self.identity = identity
        self.scale = float(placement[0, 0])
        self.position = placement[:3, 3].copy()
        self.proxies = proxies
        self.wheels = np.asarray([wheel[0] for wheel in wheels]) * self.scale
        self.radii = np.asarray([wheel[1] for wheel in wheels]) * self.scale
        if len(self.wheels) < 2 or np.any(self.radii <= 0):
            raise ValueError("Towable requires a wheel layout with positive contact radii")
        self.axle = self.wheels.mean(axis=0)
        self.terrain_fit = np.linalg.pinv((self.wheels - self.axle)[:, [0, 2]])
        self.wheel_spin = np.zeros(len(wheels))
        self.wheel_lift = np.zeros(len(wheels))
        self.contacts = np.ones(len(wheels), dtype=bool)
        self.heading = self.pitch = self.roll = self.angular_speed = 0.0
        self.velocity = np.zeros(3)
        self.brake = True
        self.revision = 0

    def model_matrix(self):
        matrix = np.eye(4)
        matrix[:3, :3] = basis(self.heading, self.pitch, self.roll) * self.scale
        matrix[:3, 3] = self.position
        return matrix

    def anchor(self, anchor):
        return self.model_matrix() @ anchor.matrix

    def collision_boxes(self, position=None, heading=None, pitch=None, roll=None):
        if position is None:
            matrix = self.model_matrix()
        else:
            matrix = np.eye(4)
            matrix[:3, :3] = basis(heading, pitch, roll) * self.scale
            matrix[:3, 3] = position
        return tuple(Box.from_bounds(lo, hi, matrix @ local) for lo, hi, local in self.proxies)

    def bounds(self):
        bounds = np.asarray([box.bounds() for box in self.collision_boxes()])
        return bounds[:, 0].min(axis=0), bounds[:, 1].max(axis=0)

    def fit(self, target, anchor, heading, space, limits=None):
        """Place the socket at target while supporting the tandem bogie on the terrain."""
        socket = anchor.matrix[:3, 3] * self.scale
        nominal = basis(heading, 0, 0)
        positions = target + (self.wheels - socket) @ nominal.T
        heights = np.array([space.ground.height(point) for point in positions])
        side_slope, _ = self.terrain_fit @ (heights - heights.mean())
        roll = float(math.atan(side_slope))
        pivot_height = np.mean(heights + self.radii)
        drawbar = socket - self.axle
        flat = basis(heading, 0, roll)
        vertical = target[1] - pivot_height - (flat @ drawbar)[1]
        if abs(vertical) > abs(drawbar[2]):
            return None
        pitch = math.asin(vertical / drawbar[2])
        rotation = basis(heading, pitch, roll)
        position = target - rotation @ socket
        hubs = position + self.wheels @ rotation.T
        grounds = np.array([space.ground.height(point) for point in hubs])
        lift = grounds + self.radii - hubs[:, 1]
        if limits is not None and (
            abs(pitch) > limits["pitch_deg"]
            or abs(roll) > limits["roll_deg"]
            or abs(lift).max() > 0.38
        ):
            return None
        return position, heading, pitch, roll, lift

    def apply(self, pose, dt):
        position, heading, pitch, roll, lift = pose
        old_basis = basis(self.heading, self.pitch, self.roll)
        changed = (heading, pitch, roll) != (self.heading, self.pitch, self.roll) or np.any(
            lift != self.wheel_lift
        )
        new_basis = basis(heading, pitch, roll)
        delta = position - self.position
        turn = math.remainder(heading - self.heading, math.tau)
        movement = delta + self.wheels @ (new_basis - old_basis).T
        self.wheel_spin = np.remainder(
            self.wheel_spin + (movement @ new_basis[:, 2]) / self.radii, math.tau
        )
        self.velocity[:] = delta / dt
        self.angular_speed = turn / dt
        self.position[:] = position
        self.heading, self.pitch, self.roll = heading, pitch, roll
        self.wheel_lift[:] = lift
        self.contacts[:] = abs(lift) < 0.38
        if np.any(delta) or changed:
            self.revision += 1

    def stop(self):
        self.velocity[:] = 0
        self.angular_speed = 0


class MagneticCoupling:
    colors = {
        CouplingState.DISCONNECTED: (1.0, 0.28, 0.25),
        CouplingState.ACQUIRING: (1.0, 0.85, 0.15),
        CouplingState.LATCHED: (0.35, 1.0, 0.4),
    }

    def __init__(self, tow_vehicle, trailer, tow_anchor, receiver, powered):
        if (
            tow_vehicle.identity == trailer.identity
            or tow_anchor.interface != "tow"
            or receiver.interface != "receive"
            or tow_anchor.technology != receiver.technology
        ):
            raise ValueError("Incompatible coupling pair")
        self.driver, self.trailer = tow_vehicle, trailer
        self.tow_anchor, self.receiver = tow_anchor, receiver
        self.powered = powered
        self.limits = {
            key: min(value, receiver.limits[key]) for key, value in tow_anchor.limits.items()
        }
        self.limits.update(
            {key: math.radians(value) for key, value in self.limits.items() if key.endswith("_deg")}
        )
        self.state = CouplingState.DISCONNECTED
        self.inhibited = False
        self.max_separation = 0.0
        self.rejection = None
        self.mating_proxies = None
        self.drawbar = float(receiver.matrix[2, 3] * trailer.scale - trailer.axle[2])
        if self.drawbar <= 0.1:
            raise ValueError("Receiver must be ahead of the tandem axle center")

    def endpoints(self):
        return self.driver.model_matrix() @ self.tow_anchor.matrix, self.trailer.anchor(
            self.receiver
        )

    def status(self):
        tow, receive = self.endpoints()
        distance = np.linalg.norm(tow[:3, 3] - receive[:3, 3])
        suffix = ""
        if distance <= 3 and self.state is not CouplingState.LATCHED:
            angle = self.alignment(tow, receive)
            suffix = f" / {distance:.2f} M / {math.degrees(angle):.0f} DEG"
            if self.receiver.requires_power and not self.powered():
                suffix += " / RECEIVER OFFLINE"
        return f"COUPLING {self.state.value}{suffix}", self.colors[self.state]

    @staticmethod
    def alignment(tow, receive):
        a, b = tow[[0, 2], 2], receive[[0, 2], 2]
        denominator = np.linalg.norm(a) * np.linalg.norm(b)
        return math.acos(float(np.clip((a @ b) / max(denominator, 1e-9), -1, 1)))

    def clear_span(self, a, b, space):
        lo, hi = np.minimum(a, b), np.maximum(a, b)
        if hasattr(space, "named_boxes"):
            boxes = (
                (lower, upper)
                for identity, lower, upper in space.named_boxes(lo, hi, self.driver)
                if identity != self.trailer.identity
            )
        else:
            boxes = space.boxes(lo, hi)
        return all(
            segment_box_distance_squared(a, b, lower, upper) >= 1e-8 for lower, upper in boxes
        )

    def _violations(self, driver_angles, trailer_angles, lift):
        heading, pitch, roll = trailer_angles
        receiver = basis(heading, 0, 0) @ self.receiver.matrix[:3, :3]
        tow = basis(driver_angles[0], 0, 0) @ self.tow_anchor.matrix[:3, :3]
        yaw = math.remainder(
            math.atan2(tow[0, 2], tow[2, 2]) - math.atan2(receiver[0, 2], receiver[2, 2]),
            math.tau,
        )
        pitch_limit, roll_limit = self.limits["pitch_deg"], self.limits["roll_deg"]
        return np.maximum(
            0,
            (
                abs(yaw) - self.limits["yaw_deg"],
                abs(pitch) - pitch_limit,
                abs(roll) - roll_limit,
                abs(pitch - driver_angles[1]) - pitch_limit,
                abs(roll - driver_angles[2]) - roll_limit,
                *(abs(lift) - 0.38),
            ),
        )

    def _reject(self, reason, conflict, initial, proposed, obstacle=None):
        self.rejection = (reason, conflict, initial, proposed, obstacle)
        self.trailer.stop()
        return False

    def step(self, dt, space, *, old_driver=None):
        self.rejection = None
        tow, receive = self.endpoints()
        target, socket = tow[:3, 3], receive[:3, 3]
        delta = target - socket
        distance = float(np.linalg.norm(delta))
        latched = self.state is CouplingState.LATCHED
        trailer = self.trailer
        old_trailer = trailer.position, trailer.heading, trailer.pitch, trailer.roll
        new_driver = self.driver.position, self.driver.heading, self.driver.pitch, self.driver.roll
        previous_driver = old_driver or new_driver
        if latched and distance < 1e-9 and np.linalg.norm(self.driver.velocity) < 1e-8:
            self.trailer.stop()
            return True
        if not latched:
            if self.inhibited and distance > self.limits["capture_m"] + 0.2:
                self.inhibited = False
            eligible = (
                not self.inhibited
                and (
                    not (self.tow_anchor.requires_power or self.receiver.requires_power)
                    or self.powered()
                )
                and distance <= self.limits["capture_m"]
                and abs(self.driver.speed) <= self.limits["approach_mps"]
                and self.alignment(tow, receive) <= self.limits["alignment_deg"]
                and delta @ tow[:3, 2] >= -self.limits["latch_m"]
                and delta @ receive[:3, 2] >= -self.limits["latch_m"]
                and self.clear_span(socket, target, space)
            )
            if not eligible:
                self.disconnect()
                if old_driver is None:
                    return True
                return self._check_contact(
                    space, previous_driver, new_driver, old_trailer, old_trailer, check_static=False
                )
            self.state = CouplingState.ACQUIRING
            self.trailer.brake = False
            # Slow to the latching speed near the target rather than snapping.
            speed = min(self.limits["pull_mps"], max(self.limits["latch_mps"] * 0.5, distance * 2))
            target = socket + delta * min(1, speed * dt / max(distance, 1e-12))
        sideways = np.array((math.cos(self.trailer.heading), 0, -math.sin(self.trailer.heading)))
        turn = float((target - socket) @ sideways) / self.drawbar
        if not latched:
            alignment_yaw = math.atan2(tow[0, 2], tow[2, 2]) - math.atan2(
                self.receiver.matrix[0, 2], self.receiver.matrix[2, 2]
            )
            error = math.remainder(alignment_yaw - self.trailer.heading, math.tau)
            alignment_rate = self.limits["pull_mps"] / (2 * self.drawbar)
            turn += float(np.clip(error, -alignment_rate, alignment_rate)) * dt
        heading = math.remainder(self.trailer.heading + turn, math.tau)
        pose = trailer.fit(target, self.receiver, heading, space)
        if pose is None:
            self._reject("terrain fit", "ground", 0, abs(float(target[1] - socket[1])))
        else:
            old_rotation = basis(*old_trailer[1:])
            hubs = trailer.position + trailer.wheels @ old_rotation.T
            lift = np.array([space.ground.height(hub) for hub in hubs]) + trailer.radii - hubs[:, 1]
            initial = self._violations(previous_driver[1:], old_trailer[1:], lift)
            proposed = self._violations(new_driver[1:], pose[1:4], pose[4])
            if not latched or (old_driver is None and distance > self.limits["latch_m"]):
                initial[:] = 0
            if np.any(proposed > 1e-7) and (
                np.any(proposed > initial + 1e-7) or not np.any(proposed < initial - 1e-7)
            ):
                index = int(np.argmax(proposed - initial))
                names = ("yaw", "terrain pitch", "terrain roll", "relative pitch", "relative roll")
                reason = (
                    names[index] if index < len(names) else f"wheel {index - len(names) + 1} lift"
                )
                self._reject(reason, "coupling / terrain", initial[index], proposed[index])
            else:
                self._check_contact(space, previous_driver, new_driver, old_trailer, pose[:4])
        if self.rejection is not None:
            if not latched:
                self.disconnect()
                if old_driver is not None:
                    return self._check_contact(
                        space,
                        previous_driver,
                        new_driver,
                        old_trailer,
                        old_trailer,
                        check_static=False,
                    )
            return not latched
        self.trailer.apply(pose, dt)
        if not latched:
            gap = np.linalg.norm(tow[:3, 3] - self.trailer.anchor(self.receiver)[:3, 3])
            relative = np.linalg.norm(self.driver.velocity - self.trailer.velocity)
            if gap <= self.limits["latch_m"] and relative <= self.limits["latch_mps"]:
                # Hold until the progressive pull reaches the final millimeters.
                if gap <= 0.001:
                    self.state = CouplingState.LATCHED
        if self.state is CouplingState.LATCHED:
            self.max_separation = max(
                self.max_separation,
                float(np.linalg.norm(tow[:3, 3] - self.trailer.anchor(self.receiver)[:3, 3])),
            )
        return True

    def _check_contact(
        self, space, old_driver, new_driver, old_trailer, new_trailer, *, check_static=True
    ):
        driver, trailer = self.driver.collision_boxes, self.trailer.collision_boxes
        initial, proposed = trailer(*old_trailer), trailer(*new_trailer)
        count = sample_count(initial, proposed)
        if old_driver is not new_driver:
            count = max(count, sample_count(driver(*old_driver), driver(*new_driver)))
        trailer_poses = pose_samples(old_trailer, new_trailer, trailer, count)
        if check_static:
            contact = obstacle_contact(space, trailer_poses, self.driver)
            if contact:
                identity, initial, peak, obstacle = contact
                return self._reject("obstacle", identity, initial, peak, obstacle)
        mating = self.mating_proxies if self.state is not CouplingState.DISCONNECTED else None
        overlap = mutual_contact(
            trailer_poses,
            pose_samples(old_driver, new_driver, driver, count),
            mating[::-1] if mating is not None else None,
        )
        if overlap:
            return self._reject("vehicle contact", self.driver.identity, *overlap)
        return True

    def release(self):
        if self.state is not CouplingState.LATCHED:
            return "COUPLING IS DISCONNECTED"
        if (
            max(abs(self.driver.speed), abs(self.driver.vertical_speed)) > 0.05
            or np.linalg.norm(self.trailer.velocity) > 0.05
        ):
            return "STOP BOTH VEHICLES BEFORE DISCONNECTING"
        self.inhibited = True
        self.disconnect()
        return "COUPLING DISCONNECTED"

    def disconnect(self):
        self.state = CouplingState.DISCONNECTED
        self.trailer.brake = True
        self.trailer.stop()

    def snapshot(self):
        trailer = self.trailer
        return {
            "trailer": trailer.identity,
            "position": trailer.position.tolist(),
            "angles": [float(trailer.heading), float(trailer.pitch), float(trailer.roll)],
            "wheel_spin": trailer.wheel_spin.tolist(),
            "inhibited": self.inhibited,
            "brake": self.state is not CouplingState.LATCHED,
            "connection": {
                "tow": [self.driver.identity, self.tow_anchor.identity],
                "receive": [trailer.identity, self.receiver.identity],
                "tow_attitude": [float(self.driver.pitch), float(self.driver.roll)],
            }
            if self.state is CouplingState.LATCHED
            else None,
        }

    def restore(self, raw, space):
        object_fields(
            raw,
            "towing",
            {"trailer", "position", "angles", "wheel_spin", "inhibited", "brake", "connection"},
        )
        require(raw["trailer"] == self.trailer.identity, "Unknown saved towable")
        position = vector(raw["position"], "trolley position")
        angles = vector(raw["angles"], "trolley angles")
        spin = vector(raw["wheel_spin"], "trolley wheels", len(self.trailer.wheels))
        require(all(abs(angle) <= math.pi for angle in angles), "Invalid trolley attitude")
        require(
            type(raw["inhibited"]) is bool
            and type(raw["brake"]) is bool
            and raw["brake"] == (raw["connection"] is None),
            "Invalid towing restraint",
        )
        connection = raw["connection"]
        if connection is not None:
            object_fields(connection, "coupling", {"tow", "receive", "tow_attitude"})
            require(
                connection["tow"] == [self.driver.identity, self.tow_anchor.identity]
                and connection["receive"] == [self.trailer.identity, self.receiver.identity]
                and not raw["inhibited"],
                "Invalid saved coupling relationship",
            )
            attitude = vector(connection["tow_attitude"], "tow attitude", 2)
            require(all(abs(angle) < math.pi / 2 for angle in attitude), "Invalid tow attitude")
            socket = np.asarray(position) + basis(*angles) @ (
                self.receiver.matrix[:3, 3] * self.trailer.scale
            )
            target = (
                self.driver.position
                + basis(self.driver.heading, *attitude) @ (self.tow_anchor.matrix[:3, 3])
            )
            require(
                np.linalg.norm(socket - target) <= self.limits["latch_m"],
                "Saved coupling anchors are separated",
            )
            self.driver.pitch, self.driver.roll = attitude
        self.trailer.position[:] = position
        self.trailer.heading, self.trailer.pitch, self.trailer.roll = angles
        self.trailer.wheel_spin[:] = spin
        rotation = basis(*angles)
        hubs = self.trailer.position + self.trailer.wheels @ rotation.T
        heights = np.array([space.ground.height(point) for point in hubs])
        lift = heights + self.trailer.radii - hubs[:, 1]
        self.trailer.wheel_lift[:] = np.clip(lift, -0.38, 0.38)
        self.trailer.contacts[:] = abs(lift) < 0.38
        self.trailer.brake = raw["brake"]
        self.inhibited = raw["inhibited"]
        self.state = CouplingState.DISCONNECTED if connection is None else CouplingState.LATCHED
        self.trailer.revision += 1
