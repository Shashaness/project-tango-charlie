"""Read-only collision and interaction overlays for the OpenGL renderer."""

import logging
from itertools import combinations

import numpy as np

from game.collision import EDGES, Box
from game.towing import CouplingState, basis

CLEAR = (0.20, 1.0, 0.42)
BLOCKED = (1.0, 0.24, 0.16)
STATIC = (0.30, 0.66, 1.0)
CONTACT = (1.0, 0.92, 0.25)
INTERACTION = (1.0, 0.40, 0.94)


class CollisionDebug:
    def __init__(self):
        self.enabled = False
        self.last_rejection = None

    def vertices(self, space, vehicles, scene, observer):
        vertices = []

        def line(start, end, color):
            vertices.extend(((*start, *color), (*end, *color)))

        def wire(box, color):
            corners = box.points()
            for a, b in EDGES:
                line(corners[a], corners[b], color)

        def axes(matrix, size):
            origin = matrix[:3, 3]
            for direction, color in zip(matrix[:3, :3].T, np.eye(3), strict=True):
                line(origin, origin + direction / np.linalg.norm(direction) * size, color)

        coupling = getattr(scene, "coupling", None)
        dynamic = {vehicle.identity: vehicle.collision_boxes() for vehicle in vehicles}
        dynamic.update({trailer.identity: trailer.collision_boxes() for trailer in space.towables})
        radius = np.array((20, 8, 20))
        static = {
            identity: Box.from_bounds(lo, hi)
            for identity, lo, hi in space.named_boxes(
                observer - radius,
                observer + radius,
                include_towables=False,
                include_registered=False,
            )
            if np.all(lo < observer + radius) and np.all(hi > observer - radius)
        }
        obstructed = set()
        for identity, boxes in dynamic.items():
            for other, box in static.items():
                if any(proxy.penetration(box) > 1e-6 for proxy in boxes):
                    obstructed.update((identity, other))
        for (first, boxes), (second, others) in combinations(dynamic.items(), 2):
            mating = (
                coupling.mating_proxies
                if coupling is not None
                and coupling.state is not CouplingState.DISCONNECTED
                and (first, second) == (coupling.driver.identity, coupling.trailer.identity)
                else None
            )
            if any(
                a.penetration(b) > 1e-6
                for i, a in enumerate(boxes)
                for j, b in enumerate(others)
                if (i, j) != mating
            ):
                obstructed.update((first, second))

        key = None
        for driver in vehicles:
            rejection = getattr(driver, "rejection", None)
            entity = driver.identity
            if not rejection and coupling is not None and driver is coupling.driver:
                rejection = coupling.rejection
                entity = coupling.trailer.identity
            if rejection:
                reason, other, initial, peak, obstacle = rejection
                obstructed.update((entity, other))
                if obstacle is not None:
                    wire(obstacle, BLOCKED)
                key = (entity, reason, other)
                if key != self.last_rejection:
                    travel, turn, *proposed_angles = driver.rejected_motion
                    separation = None
                    trailer_angles = None
                    if coupling is not None:
                        tow, receive = coupling.endpoints()
                        separation = float(np.linalg.norm(tow[:3, 3] - receive[:3, 3]))
                        trailer = coupling.trailer
                        trailer_angles = np.degrees((trailer.heading, trailer.pitch, trailer.roll))
                    logging.getLogger(__name__).warning(
                        "%s blocked by %s (%s). Travel %.5f m, turn %.3f deg, Jeep angles %s deg, "
                        "current Jeep %s deg, trailer %s deg, anchors %s m, violation %.6f → %.6f",
                        entity,
                        other,
                        reason,
                        travel,
                        np.degrees(turn),
                        np.degrees(proposed_angles),
                        np.degrees((driver.heading, driver.pitch, driver.roll)),
                        trailer_angles,
                        separation,
                        initial,
                        peak,
                    )
        self.last_rejection = key

        for identity, boxes in dynamic.items():
            for box in boxes:
                wire(box, BLOCKED if identity in obstructed else CLEAR)
        for identity, box in static.items():
            wire(box, BLOCKED if identity in obstructed else STATIC)
        for driver in vehicles:
            matrix = driver.model_matrix()
            hubs = driver._hubs.copy()
            hubs[:, 1] = driver.wheel_heights
            for i, hub in enumerate(hubs @ matrix[:3, :3].T + driver.position):
                point = hub - (0, driver._radii[i], 0)
                line(hub, point, CONTACT if driver.contacts[i] else BLOCKED)
                line(point - (0.16, 0, 0), point + (0.16, 0, 0), CONTACT)
        if coupling is not None:
            trailer = coupling.trailer
            rotation = basis(trailer.heading, trailer.pitch, trailer.roll)
            hubs = trailer.wheels.copy()
            hubs[:, 1] += trailer.wheel_lift
            for i, hub in enumerate(hubs @ rotation.T + trailer.position):
                point = hub - (0, trailer.radii[i], 0)
                line(hub, point, CONTACT if trailer.contacts[i] else BLOCKED)
                line(point - (0.16, 0, 0), point + (0.16, 0, 0), CONTACT)
            tow, receive = coupling.endpoints()
            axes(tow, 0.62)
            axes(receive, 0.42)
            line(tow[:3, 3], receive[:3, 3], CONTACT)
            axes(scene.battery_matrix(), 0.52)
            for half, transform in (
                (
                    np.asarray(scene.objects["trolley_battery_bay"].spec["size"]) / 2,
                    scene.battery_interaction_matrix(),
                ),
                (
                    np.asarray(scene.objects["battery_original"].spec["size"]) / 2,
                    scene.battery_matrix(),
                ),
            ):
                wire(Box.from_bounds(-half, half, transform), INTERACTION)
        return vertices
