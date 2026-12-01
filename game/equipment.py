"""Equipment power, exclusive physical cargo slots, and scoped access credentials."""

import json
import math
from dataclasses import dataclass, replace
from enum import Enum

import numpy as np

from engine.jeep_asset import jeep_cargo_volumes, load_jeep
from engine.vehicle_asset import coupling_anchors, static_collision_proxies, static_vehicle
from game.campaign import JEEP, number
from game.collision import Box
from game.interactive import InteractiveObject, InteractiveScene
from game.items import Container, Item, ItemRegistry, Location, Slot, load_products
from game.player_control import EYE_HEIGHT, UP, segment_box_distance_squared
from game.quests.manager import Event
from game.towing import CouplingState, MagneticCoupling, Towable, basis
from game.world_manifest import object_fields, require, vector


class Condition(str, Enum):
    SERVICEABLE = "serviceable"
    DETERIORATED = "deteriorated"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Battery:
    interface: str
    condition: Condition
    charge: float

    def supplies(self, interface, minimum):
        return (
            self.interface == interface
            and self.condition is Condition.SERVICEABLE
            and self.charge >= minimum
        )

    @property
    def charge_label(self):
        return "DEPLETED" if self.charge == 0 else f"{self.charge:.0%} CHARGE"


@dataclass(frozen=True)
class PowerRequirement:
    interface: str
    minimum_charge: float

    def satisfied_by(self, battery):
        return battery.supplies(self.interface, self.minimum_charge)


@dataclass(frozen=True)
class Credential:
    level: str
    facilities: tuple
    equipment: tuple
    vehicles: tuple

    def permits(self, kind, target):
        return target in getattr(self, kind)


class RecoveryScene(InteractiveScene):
    """Attach cargo to runtime transforms while retaining the existing T/O interaction API."""

    def __init__(self, objects, recovery, world, *, use_test_placement=False):
        actor = world.controlled_entity
        config = json.loads(recovery.read_text())
        additions = config["objects"]
        authored = json.loads(objects.read_text())["objects"]
        self.legacy_object_ids = set(authored)
        shift = authored["trolley"]["position"][2] - 4470
        for spec in additions.values():
            spec["position"][2] += shift
        super().__init__(objects, additions, sdk_vehicles=config.get("sdk_vehicles"))
        self.settings = config["cargo"]
        self.towing_config = config.get("towing")
        self.trolley_config = config.get("sdk_vehicles", {}).get("trolley", {})
        self.test_placement = (
            self.trolley_config.get("test_placement") if use_test_placement else None
        )
        self.towable = None
        self.coupling = None
        self.battery_attachment = None
        requirement = config["power"]["trolley"]
        self.trolley_power = PowerRequirement(
            requirement["interface"], number(requirement["minimum_charge"], "minimum charge", 0, 1)
        )
        self.credentials = {
            key: Credential(
                entry["level"], *(tuple(entry[k]) for k in ("facilities", "equipment", "vehicles"))
            )
            for key, entry in config["credentials"].items()
        }
        batteries = self.settings["batteries"]
        self.items = ItemRegistry(load_products(recovery.with_name("item_products.json")))
        self.hand = Location(Slot.CARRIED, actor)
        self.pocket = Location(Slot.INVENTORY, actor)
        self.trolley_bay = Location(Slot.INSTALLED, "trolley", "battery")
        self.rack = tuple(
            Location(Slot.RACK, "battery_station", key) for key in config["charging_slots"]
        )
        self.rack_positions = {
            location: (
                self.objects[placement].spec["position"]
                if isinstance(placement, str)
                else (placement[0], placement[1], placement[2] + shift)
            )
            for location, placement in zip(
                self.rack, config["charging_slots"].values(), strict=True
            )
        }
        for rule in (
            Container(self.hand, "Carried", max_count=1),
            Container(self.pocket, "Inventory"),
            Container(self.trolley_bay, "ATAT-773 Battery Bay", self.trolley_power.interface, 1),
            *(
                Container(loc, "Battery Service Slot", self.trolley_power.interface, 1)
                for loc in self.rack
            ),
        ):
            self.items.containers[rule.location] = rule
        self.vehicles = {}
        self.cargo_targets = {}
        self.cargo_options = {}
        self.browsing = None
        for entity in world.entities:
            if entity.asset.kind == "ground_vehicle":
                self.register_cargo(entity.identity, jeep_cargo_volumes(entity.asset.path))
        initial = {
            key: Item(
                key,
                spec["interface"],
                self.trolley_bay
                if spec["slot"] == "installed"
                else Location(Slot.RACK, "battery_station", spec["rack_slot"]),
                self.objects[key].spec["position"],
                Battery(
                    spec["interface"],
                    Condition(spec["condition"]),
                    number(spec["charge"], key, 0, 1),
                ),
            )
            for key, spec in batteries.items()
        }
        for key, part in config["credential_products"].items():
            initial[key] = Item(key, part, Location(Slot.WORLD), self.objects[key].spec["position"])
        self.items.restore(initial)
        self.objects["office_key"].spec.update(
            name="MAINTENANCE ACCESS CARD",
            description="ELECTRONIC CREDENTIAL FOR HANGAR B.",
            size=(0.14, 0.026, 0.09),
        )
        self.objects["crane_station"].spec["name"] = "CRN-329 MOBILE CRANE"
        self.objects["trolley"].spec["name"] = "ATAT-773 RECOVERY TROLLEY"
        self.pilot = None
        self.actor = actor
        self.distance = 0.0
        self.last_feet = None
        self.last_visual = None

    @property
    def batteries(self):
        return {
            key: item.state
            for key, item in self.items.instances.items()
            if isinstance(item.state, Battery)
        }

    @property
    def cargo(self):
        return {
            key: item
            for key, item in self.items.instances.items()
            if isinstance(item.state, Battery)
        }

    def register_cargo(self, owner, definitions):
        for compartment, (name, volume) in definitions.items():
            location = Location(Slot.VEHICLE, owner, compartment)
            target = (
                "jeep_cargo_bay"
                if owner == JEEP and compartment == "cargo"
                else f"cargo:{owner}:{compartment}"
            )
            self.items.containers[location] = Container(location, name, volume=volume)
            self.cargo_targets[target] = location

    def bind(self, vehicles, pilot):
        self.pilot = pilot
        self.vehicles = {vehicle.identity: vehicle for vehicle in vehicles}
        self.last_feet = pilot.position.copy()
        if self.coupling is not None:
            self.anchors["tow_connection"] = self.coupling.endpoints()[1][:3, 3]

    def configure_towing(self, game):
        config = self.towing_config
        if config is None:
            return
        driver = next(v for v in game.world.ground_vehicles if v.identity == config["vehicle"])
        model = load_jeep(game.world.ground_vehicle_assets[driver.identity], decode_images=False)
        path, local = self._sdk_visuals["trolley"]
        trailer_model, nodes = static_vehicle(path, decode_images=False)
        tow = coupling_anchors(model).get(config["tow_anchor"])
        receive = coupling_anchors(trailer_model).get(config["receiver_anchor"])
        if tow is None or receive is None:
            return
        placement = local.copy()
        placement[:3, 3] += self.objects["trolley"].position
        if self.test_placement is not None:
            heading = math.radians(self.test_placement["heading_deg"])
            rotation = basis(heading, 0, 0)
            offset = placement[:3, 3] - self.objects["trolley"].position
            offset[1] = placement[1, 3] - self.trolley_config.get("ground_y", 0)
            placement[:3, 3] = self.test_placement["position"] + rotation @ offset
        else:
            heading = 0.0
        wheels = []
        for node in nodes.values():
            if node.extras["ptc_role"] != "wheel_hub":
                continue
            center = node.world_matrix[:3, 3]
            spin = next(
                child for child in node.children if child.extras["ptc_role"] == "wheel_spin"
            )
            bottom = min(
                (
                    trailer_model.primitives[index].positions @ child.world_matrix[1, :3]
                    + child.world_matrix[1, 3]
                ).min()
                for child in spin.children
                for index in child.meshes
            )
            wheels.append((node.extras["ptc_id"], center, center[1] - bottom))
        wheels.sort(key=lambda row: row[0])
        self.tow_wheel_ids = tuple(row[0] for row in wheels)
        cuts = tuple(self.trolley_config["collision_section_cuts"])
        proxies = static_collision_proxies(path, cuts)
        self.towable = Towable(
            "trolley",
            placement,
            proxies,
            [(center, radius) for _, center, radius in wheels],
        )
        self.towable.heading = heading
        game.player_control.space.towables.append(self.towable)
        config = self.trolley_config["battery_attachment"]
        anchor = nodes.get(config["anchor"])
        self.battery_attachment = np.eye(4)
        if anchor is None:
            self.battery_attachment[:3, 3] = config["fallback_center"]
        else:
            if anchor.extras["ptc_role"] != "attachment":
                raise ValueError("Battery anchor must use the SDK attachment role")
            self.battery_attachment[:] = anchor.world_matrix
            self.battery_attachment[:3, :3] /= np.linalg.norm(
                self.battery_attachment[:3, :3], axis=0
            )
        self.battery_interaction_offset = np.asarray(config["interaction_offset_m"])
        hitch_points = [
            model.primitives[index].positions @ node.world_matrix[:3, :3].T
            + node.world_matrix[:3, 3]
            for node in model.nodes
            if node.extras.get("ptc_role") == "coupling_visual"
            and node.parent.extras.get("ptc_id") == tow.identity
            for index in node.meshes
        ]
        if hitch_points:
            points = np.concatenate(hitch_points)
            driver.hitch_bounds = points.min(axis=0), points.max(axis=0)
        self.coupling = MagneticCoupling(
            driver, self.towable, tow, receive, lambda: self.electrically_operational
        )
        if cuts and len(proxies) == len(cuts) + 1 and driver.hitch_bounds is not None:
            self.coupling.mating_proxies = (1, len(proxies) - 1)
        driver.coupling_step = self.coupling.step
        driver.coupled_towable = self.towable

    def obstacles(self, lo, hi):
        rows = list(super().obstacles(lo, hi))
        if self.towable is not None:
            for proxy in self.towable.collision_boxes():
                lower, upper = proxy.bounds()
                if np.all(lower <= hi) and np.all(upper >= lo):
                    rows.append((lower, upper))
        return np.asarray(rows).reshape((-1, 2, 3))

    def _bounds(self, obj):
        if self.towable is not None and obj.identity == "trolley":
            return self.towable.bounds()
        return super()._bounds(obj)

    def visual_rows(self):
        for path, matrix, sdk in super().visual_rows():
            if self.towable is not None and path == self._sdk_visuals["trolley"][0]:
                matrix = self.towable.model_matrix()
            yield path, matrix, sdk

    def pose_trolley_wheels(self, model):
        if self.towable is None:
            return
        nodes = {node.extras.get("ptc_id"): node for node in model.nodes}
        for key, spin, lift in zip(
            self.tow_wheel_ids, self.towable.wheel_spin, self.towable.wheel_lift, strict=True
        ):
            from math import cos, sin

            nodes[key].set_delta(translation=(0, lift / self.towable.scale, 0))
            nodes[f"{key}.spin"].set_delta(rotation=(sin(spin / 2), 0, 0, cos(spin / 2)))

    def battery_matrix(self):
        matrix = self.towable.model_matrix() @ self.battery_attachment
        matrix[:3, :3] /= self.towable.scale
        return matrix

    def battery_interaction_matrix(self):
        matrix = self.battery_matrix()
        matrix[:3, 3] += matrix[:3, :3] @ self.battery_interaction_offset
        return matrix

    def _release_option(self, pilot, space):
        if self.coupling is None or self.coupling.state is not CouplingState.LATCHED:
            return None
        point = self.coupling.endpoints()[0][:3, 3]
        if (
            not pilot.grounded
            or np.linalg.norm(point - pilot.position) > 1.65
            or not self.coupling.clear_span(pilot.position + EYE_HEIGHT * UP, point, space)
        ):
            return None
        return InteractiveObject(
            "disconnect_coupling", {"name": "Magnetic Hitch", "position": point}, 0, 0, False
        )

    def occupying(self, slot):
        return next((key for key, item in self.items.instances.items() if item.slot is slot), None)

    def inventory(self, actor):
        return frozenset(self.items.contents(Location(Slot.INVENTORY, actor)))

    def collect(self, obj, actor):
        self.items.transfer(obj.identity, Location(Slot.INVENTORY, actor))

    def visible(self, obj):
        item = self.items.instances.get(obj.identity)
        if item and item.slot in (Slot.INVENTORY, Slot.VEHICLE, Slot.CONTAINED):
            return False
        return super().visible(obj)

    def authorized(self, actor, kind, target):
        return actor is not None and any(
            self.credentials[key].permits(kind, target)
            for key in self.inventory(actor) & self.credentials.keys()
        )

    def unlock_allowed(self, obj, actor):
        if obj.identity == "personnel_door":
            return self.authorized(actor, "facilities", "hangar_b")
        return super().unlock_allowed(obj, actor)

    def compatible(self, key):
        battery = self.items.instances[key].state
        return isinstance(battery, Battery) and self.trolley_power.satisfied_by(battery)

    @property
    def electrically_operational(self):
        installed = self.occupying(Slot.INSTALLED)
        return installed is not None and self.compatible(installed)

    @property
    def readiness(self):
        return {
            "towable": True,
            "powered": self.electrically_operational,
            "stabilized": False,
            "securing_available": self.electrically_operational,
            "ready_to_secure_aircraft": False,
            "ready_for_loaded_transport": False,
        }

    @property
    def movement_scale(self):
        return self.settings["carry_speed"] if self.occupying(Slot.CARRIED) else 1.0

    def transform(self, key):
        cargo = self.cargo[key]
        matrix = np.eye(4)
        if cargo.slot is Slot.VEHICLE:
            return self.cargo_matrix(cargo.location)
        if cargo.slot is Slot.CARRIED and self.pilot is not None:
            forward = self.pilot.forward
            matrix[:3, :3] = np.column_stack((np.cross(UP, forward), UP, forward))
            matrix[:3, 3] = self.pilot.position + 0.77 * forward + 1.05 * UP
        elif cargo.slot is Slot.INSTALLED and self.towable is not None:
            matrix = self.battery_matrix()
        else:
            point = (
                self.objects["battery_original"].spec["position"]
                if cargo.slot is Slot.INSTALLED
                else self.rack_positions.get(cargo.location, cargo.position)
            )
            matrix[:3, 3] = point
        return matrix

    def _point(self, obj):
        if obj.identity in self.cargo:
            return self.transform(obj.identity)[:3, 3]
        if self.towable is not None:
            if obj.identity == "trolley":
                return np.mean(self.towable.bounds(), axis=0)
            if obj.identity == "trolley_battery_bay":
                return self.battery_interaction_matrix()[:3, 3]
        if obj.identity in self.cargo_targets:
            return self.cargo_matrix(self.cargo_targets[obj.identity])[:3, 3]
        return super()._point(obj)

    def render_rows(self):
        for obj in self.objects.values():
            if obj.identity not in self.cargo and self.draw_box(obj):
                yield (*self._bounds(obj), obj.spec["color"])

    def oriented_boxes(self):
        for key in self.cargo:
            if not self.visible(self.objects[key]):
                continue
            obj = self.objects[key]
            half = np.asarray(obj.spec["size"]) / 2
            yield -half, half, obj.spec["color"], self.transform(key)

    def cargo_matrix(self, location):
        local = self.items.containers[location].volume
        vehicle = self.vehicles.get(location.owner)
        return local if vehicle is None else vehicle.model_matrix() @ local

    def _cargo_reachable(self, location, pilot):
        if location.owner not in self.vehicles or not pilot.grounded:
            return False
        matrix = self.cargo_matrix(location)
        eye = pilot.position + EYE_HEIGHT * UP
        local = np.linalg.solve(matrix, (*eye, 1))
        closest = matrix @ (*np.clip(local[:3], -1, 1), 1)
        feet = np.linalg.solve(matrix, (*pilot.position, 1))
        ground_closest = matrix @ (*np.clip(feet[:3], -1, 1), 1)
        return (
            np.linalg.norm(eye - closest[:3]) <= 1.5
            and np.linalg.norm((pilot.position - ground_closest[:3])[[0, 2]]) <= 1.25
        )

    def _cargo_option(self, key, name, location, item=None):
        self.cargo_options[key] = location, item
        return InteractiveObject(
            key,
            {
                "name": name,
                "type": "equipment",
                "cargo_selection": True,
                "position": self.cargo_matrix(location)[:3, 3],
                "marker": True,
                "color": (0, 0, 0),
                "size": (1, 1, 1),
            },
            0,
            0,
            False,
        )

    def candidates(self, pilot, space):
        self.cargo_options.clear()
        if self.browsing is not None:
            if self._cargo_reachable(self.browsing, pilot) and not self.items.contents(self.hand):
                location = self.browsing
                name = self.items.containers[location].name
                return [
                    *(
                        self._cargo_option(
                            f"cargo-item:{key}", self.objects[key].spec["name"], location, key
                        )
                        for key in self.items.contents(location)
                    ),
                    self._cargo_option("cargo-close", f"Close {name}", location),
                ]
            self.browsing = None
        options = super().candidates(pilot, space)
        release = self._release_option(pilot, space)
        if release is not None:
            options.append(release)
        for key, location in self.cargo_targets.items():
            if self._cargo_reachable(location, pilot):
                options.append(
                    self._cargo_option(key, self.items.containers[location].name, location)
                )
        return options

    def in_reach(self, obj, pilot, space):
        if obj.identity == "disconnect_coupling":
            return self._release_option(pilot, space) is not None
        if self.towable is not None and obj.identity in ("trolley", "trolley_battery_bay"):
            if not self.visible(obj) or not pilot.grounded:
                return False
            eye = pilot.position + EYE_HEIGHT * UP
            if obj.identity == "trolley":
                boxes = self.towable.collision_boxes()
            else:
                half = np.asarray(obj.spec["size"]) / 2
                boxes = (Box.from_bounds(-half, half, self.battery_interaction_matrix()),)
            points = [
                box.center
                + box.axes @ np.clip(box.axes.T @ (eye - box.center), -box.half, box.half)
                for box in boxes
            ]
            point = min(points, key=lambda p: np.linalg.norm(p - eye))
            return np.linalg.norm(eye - point) <= obj.spec.get("reach", 2.3) and all(
                segment_box_distance_squared(eye, point, lo, hi) >= 1e-9
                for identity, lo, hi in space.named_boxes(
                    np.minimum(eye, point), np.maximum(eye, point)
                )
                if identity != self.towable.identity
            )
        cargo = self.cargo.get(obj.identity)
        if cargo and cargo.slot in (Slot.VEHICLE, Slot.INSTALLED):
            return False
        return super().in_reach(obj, pilot, space)

    def solid(self, obj):
        if obj.identity == "trolley" and self.towable is not None:
            return False
        cargo = self.cargo.get(obj.identity)
        if cargo:
            return cargo.slot in (Slot.WORLD, Slot.RACK) or (
                cargo.slot is Slot.INSTALLED and self.towable is None
            )
        return super().solid(obj)

    def action(self, obj):
        if obj.identity == "disconnect_coupling":
            return "DISCONNECT COUPLING"
        cargo = self.cargo.get(obj.identity)
        if cargo:
            return "SET DOWN" if cargo.slot is Slot.CARRIED else "LIFT"
        if obj.identity in self.cargo_options:
            location, item = self.cargo_options[obj.identity]
            if item is not None:
                return "RETRIEVE ITEM"
            if obj.identity == "cargo-close":
                return "CLOSE CARGO"
            return "STORE CARRIED ITEM" if self.items.contents(self.hand) else "ACCESS CARGO"
        if obj.identity == "battery_station" and self.occupying(Slot.CARRIED):
            return "RETURN BATTERY"
        if obj.identity == "trolley_battery_bay":
            if self.occupying(Slot.INSTALLED):
                return "INSPECT" if self.electrically_operational else "REMOVE BATTERY"
            return "INSTALL BATTERY" if self.occupying(Slot.CARRIED) else "INSPECT"
        return super().action(obj)

    def describe(self, obj):
        key = obj.identity
        if key in self.cargo:
            battery = self.batteries[key]
            compatible = (
                "ATAT-773 COMPATIBLE"
                if battery.interface == self.trolley_power.interface
                else ("INCOMPATIBLE WITH ATAT-773")
            )
            return f"{battery.condition.value.upper()} / {battery.charge_label} / {compatible}"
        if key == "trolley":
            installed = self.occupying(Slot.INSTALLED)
            label = self.batteries[installed].charge_label if installed else "MISSING"
            state = "ONLINE" if self.electrically_operational else "OFFLINE"
            ending = (
                "RECOVERY CONTROLS AVAILABLE."
                if self.electrically_operational
                else ("REPLACEMENT BATTERY REQUIRED.")
            )
            return (
                f"AIRCRAFT RECOVERY PLATFORM. MECHANICAL TOWING AVAILABLE. BATTERY {label}. "
                f"STABILIZATION AND CARGO SECURING {state}. {ending}"
            )
        if key == "trolley_battery_bay":
            installed = self.occupying(Slot.INSTALLED)
            return self.describe(self.objects[installed]) if installed else "BATTERY SLOT EMPTY."
        if key in self.cargo_options:
            return self.cargo_description(*self.cargo_options[key])
        if key == "crane_station":
            available = self.authorized(self.actor, "vehicles", "crn-329")
            return "MOBILE RECOVERY CRANE. VEHICLE AUTHORIZATION REQUIRED. " + (
                "COMPATIBLE CARD PRESENT." if available else "COMPATIBLE ACCESS CARD NOT PRESENT."
            )
        return super().describe(obj)

    def cargo_description(self, location, item):
        if item is not None:
            return self.describe(self.objects[item])
        count = len(self.items.contents(location))
        return f"{count} STORED" if count else "CARGO AREA EMPTY."

    def _drop(self, key, pilot, space):
        directions = (
            pilot.forward,
            -pilot.forward,
            np.cross(pilot.forward, UP),
            np.cross(UP, pilot.forward),
        )
        half = np.asarray(self.objects[key].spec["size"]) / 2
        for direction in directions:
            feet = pilot.position + direction * 1.05
            feet[1] = space.terrain(feet)
            point = feet + UP * half[1]
            overlap = any(
                other != key
                and self.visible(self.objects[other])
                and np.all(
                    np.abs(self.transform(other)[:3, 3] - point)
                    < half + np.asarray(self.objects[other].spec["size"]) / 2
                )
                for other in self.cargo
            )
            if not overlap and not space.blocked(
                feet, radius=max(half[[0, 2]]), height=2 * half[1]
            ):
                self._transfer(key, Location(Slot.WORLD), position=tuple(point))
                return True
        return False

    def _transfer(self, key, location, *, position=None):
        self.items.transfer(key, location, position=position)
        self.distance = 0.0
        if self.pilot is not None:
            self.last_feet = self.pilot.position.copy()
        self.revision += 1

    def tick_cargo(self, control, previous_drive_position):
        if self.pilot is None:
            return False
        released = False
        carried = self.occupying(Slot.CARRIED)
        if carried is not None:
            feet = self.pilot.position
            self.distance += float(np.linalg.norm((feet - self.last_feet)[[0, 2]]))
            if self.distance >= self.settings["handle_distance"]:
                released = self._drop(carried, self.pilot, control.space)
            self.last_feet = feet.copy()
        if previous_drive_position is not None and control.active is not None:
            vehicle = control.active.vehicle
            delta = vehicle.position - previous_drive_position
            distance = float(np.linalg.norm(delta[[0, 2]]))
            if distance:
                for key, item in self.items.instances.items():
                    if item.slot is Slot.VEHICLE and item.location.owner == vehicle.identity:
                        self.items.instances[key] = replace(
                            item, transport_m=item.transport_m + distance
                        )
        if self.coupling is not None:
            self.anchors["tow_connection"] = self.coupling.endpoints()[1][:3, 3]
        moving = (
            self.towable.revision if self.towable else None,
            *(
                tuple(self.transform(key).flat)
                for key, item in self.cargo.items()
                if item.slot is Slot.CARRIED
            ),
        )
        if moving != self.last_visual:
            self.revision += 1
            self.last_visual = moving
        return released

    def interact(self, identity, actor, pilot, space, now, occupants, *, action=None):
        if identity == "disconnect_coupling":
            if actor != self.actor or self._release_option(pilot, space) is None:
                return (), "COUPLING IS OUT OF REACH"
            if action == "INSPECT":
                return (), self.coupling.status()[0]
            if action not in (None, "DISCONNECT COUPLING"):
                return (), "ACTION UNAVAILABLE"
            message = self.coupling.release()
            if self.coupling.state is CouplingState.DISCONNECTED:
                self.revision += 1
            return (), message
        if identity in self.cargo_options:
            return self._interact_cargo(identity, actor, pilot, now, action)
        obj = self.objects.get(identity)
        if obj is None or not self.in_reach(obj, pilot, space) or action == "INSPECT":
            return super().interact(identity, actor, pilot, space, now, occupants, action=action)
        if actor not in obj.spec.get("actors", (actor,)):
            return (), "ACCESS DENIED"
        expected = self.action(obj)
        if action is not None and action != expected:
            return (), "ACTION UNAVAILABLE"
        if expected == "INSPECT" or (
            identity not in self.cargo
            and identity not in ("battery_station", "trolley_battery_bay")
        ):
            return super().interact(identity, actor, pilot, space, now, occupants, action=action)
        carried = self.occupying(Slot.CARRIED)
        installed = self.occupying(Slot.INSTALLED)

        def result(kind, key, message):
            return (
                Event(kind, actor, identity, tuple(pilot.position), now, data={"battery": key}),
            ), message

        if expected == "SET DOWN":
            if self._drop(identity, pilot, space):
                return result("CARGO_RELEASED", identity, "BATTERY SET DOWN")
            return (), "NO CLEAR SPACE TO SET DOWN THE BATTERY"
        if expected == "LIFT":
            if carried:
                return (), "SET DOWN THE BATTERY YOU ARE HOLDING FIRST"
            self._transfer(identity, self.hand)
            return result("CARGO_LIFTED", identity, "BATTERY LIFTED")
        if expected == "RETURN BATTERY":
            battery = self.batteries.get(carried)
            if not battery or battery.interface != self.trolley_power.interface:
                return (), "INCOMPATIBLE WITH THE BATTERY SERVICE STATION"
            slot = next((slot for slot in self.rack if not self.items.contents(slot)), None)
            if slot is None:
                return (), "BATTERY SERVICE SLOTS ARE FULL"
            self._transfer(carried, slot)
            return result("BATTERY_RETURNED", carried, "BATTERY RETURNED TO SERVICE STATION")
        if installed:
            if carried:
                return (), "SET DOWN THE BATTERY YOU ARE HOLDING FIRST"
            self._transfer(installed, self.hand)
            return result("COMPONENT_REMOVED", installed, "BATTERY REMOVED FROM ATAT-773")
        if not self.compatible(carried):
            return (), "ATAT-773 REQUIRES A COMPATIBLE SERVICEABLE CHARGED BATTERY"
        self._transfer(carried, self.trolley_bay)
        return result(
            "COMPONENT_INSTALLED", carried, "POWER RESTORED: ATAT-773 RECOVERY CONTROLS AVAILABLE"
        )

    def _interact_cargo(self, identity, actor, pilot, now, action):
        location, item = self.cargo_options[identity]
        rule = self.items.containers[location]
        vehicle = self.vehicles.get(location.owner)
        if actor != self.actor or any(
            not self.authorized(actor, "vehicles", key) for key in rule.access
        ):
            return (), "ACCESS DENIED"
        if not self._cargo_reachable(location, pilot):
            return (), "CARGO IS OUT OF REACH"
        if max(abs(vehicle.speed), abs(vehicle.vertical_speed)) > 0.05:
            return (), "STOP THE VEHICLE BEFORE HANDLING CARGO"
        if action == "INSPECT":
            return (), self.cargo_description(location, item)
        if identity == "cargo-close":
            self.browsing = None
            return (), f"CLOSED {rule.name}"
        if item is not None:
            if self.items.instances[item].location != location or self.items.contents(self.hand):
                return (), "ITEM UNAVAILABLE"
            self._transfer(item, self.hand)
            self.browsing = None
            return (
                Event(
                    "CARGO_UNLOADED",
                    actor,
                    identity,
                    tuple(pilot.position),
                    now,
                    data={"battery": item},
                ),
            ), f"RETRIEVED: {self.objects[item].spec['name']}"
        contents = self.items.contents(location)
        carrying = self.items.contents(self.hand)
        if carrying:
            (key,) = carrying
            self._transfer(key, location)
            return (
                Event(
                    "CARGO_LOADED",
                    actor,
                    identity,
                    tuple(pilot.position),
                    now,
                    data={"battery": key},
                ),
            ), f"STORED IN {rule.name}"
        if not contents:
            return (), "CARGO AREA EMPTY."
        self.browsing = location
        return (), "SELECT AN ITEM WITH O AND RETRIEVE WITH T"

    def cargo_snapshot(self):
        return {
            "distance": self.distance,
            "items": {
                key: {
                    "part_number": item.part_number,
                    "location": [item.slot.value, item.location.owner, item.location.compartment],
                    "position": list(map(float, item.position)),
                    "transport_m": item.transport_m,
                    "state": (
                        {"charge": item.state.charge, "condition": item.state.condition.value}
                        if isinstance(item.state, Battery)
                        else None
                    ),
                }
                for key, item in self.items.instances.items()
            },
        }

    def restore_legacy_inventory(self, object_states):
        for key in self.credentials:
            if object_states[key][3] is not None:
                self.items.transfer(key, self.pocket)

    def restore_cargo(self, raw, *, legacy=False, object_states=None):
        object_fields(raw, "cargo", {"distance", "items"})
        initial = self.items.instances
        object_fields(raw["items"], "cargo identities", set(self.cargo if legacy else initial))
        replacement = initial.copy()
        for key, saved in raw["items"].items():
            item = initial[key]
            state = item.state
            if legacy:
                object_fields(
                    saved, key, {"charge", "condition", "slot", "position", "transport_m"}
                )
                slot = Slot(saved["slot"])
                location = {
                    Slot.WORLD: Location(Slot.WORLD),
                    Slot.CARRIED: self.hand,
                    Slot.VEHICLE: Location(Slot.VEHICLE, JEEP, "cargo"),
                    Slot.INSTALLED: self.trolley_bay,
                }.get(slot)
                if slot is Slot.RACK:
                    require(item.location in self.rack, "Invalid legacy service rack item")
                    location = item.location
                require(location is not None, "Invalid legacy location")
                raw_state = {field: saved[field] for field in ("charge", "condition")}
            else:
                object_fields(
                    saved, key, {"part_number", "location", "position", "transport_m", "state"}
                )
                require(saved["part_number"] == item.part_number, f"Invalid product for {key}")
                loc = saved["location"]
                require(
                    isinstance(loc, list)
                    and len(loc) == 3
                    and all(value is None or isinstance(value, str) for value in loc),
                    f"Invalid location for {key}",
                )
                location = Location(Slot(loc[0]), *loc[1:])
                raw_state = saved["state"]
            if isinstance(state, Battery):
                object_fields(raw_state, key, {"charge", "condition"})
                state = Battery(
                    state.interface,
                    Condition(raw_state["condition"]),
                    number(raw_state["charge"], key, 0, 1),
                )
            else:
                require(
                    raw_state is None and location.slot in (Slot.INVENTORY, Slot.WORLD),
                    f"Invalid credential state for {key}",
                )
            replacement[key] = replace(
                item,
                location=location,
                state=state,
                position=vector(saved["position"], key),
                transport_m=number(saved["transport_m"], key, 0, 1e9),
            )
        if legacy and object_states:
            for key in self.credentials:
                if object_states[key][3] is not None:
                    replacement[key] = replace(initial[key], location=self.pocket)
        distance = number(raw["distance"], "handling distance", 0, 1e6)
        require(
            not distance or any(i.location == self.hand for i in replacement.values()),
            "Only carried cargo has handling distance",
        )
        self.items.restore(replacement)
        self.distance = distance
        self.revision += 1
