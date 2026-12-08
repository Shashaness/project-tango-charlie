"""Own the application frame dispatch and canonical interior transitions."""

import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from enum import Enum

from OpenGL import GL

from engine.building_renderer import BuildingRenderer, LoadingScreen
from engine.pedestrian_camera import PedestrianCamera
from game.building_definitions import BUILDINGS
from game.building_mode import BuildingMode, door_target, load_room
from game.player_control import ControlMode

LOG = logging.getLogger(__name__)


class Mode(Enum):
    NORMAL = "NORMAL"
    BUILDING = "BUILDING"


class NormalMode:
    def __init__(self, game):
        self.game = game
        self.updates = 0

    def activate(self):
        GL.glClearColor(0.03, 0.07, 0.12, 1.0)

    def suspend(self):
        pass

    def update(self, dt):
        self.game.update(dt)
        self.updates += 1

    def render(self, buildings):
        game = self.game

        def draw_buildings():
            if game.player_vehicle.flight_state.environment.name == "ATMOSPHERE":
                for room in buildings.values():
                    room.renderer.exterior(game.renderer.camera)

        game.renderer.render(draw_world_objects=draw_buildings)


class GameplayModes:
    def __init__(self, game, definitions=BUILDINGS):
        self.game = game
        self.connection = getattr(game, "connection", None)
        self.definitions = definitions
        self.normal = NormalMode(game)
        self.mode = Mode.NORMAL
        self.building = None
        self.pending = None
        self.waiting = False
        self.jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="PTC building")
        self.started = time.monotonic()
        self.futures = {
            identity: self.jobs.submit(load_room, definition)
            for identity, definition in definitions.items()
        }
        self.rooms = {}
        self.failed = {}
        self.load_ms = {}
        self.loading = LoadingScreen()
        self.size = (game.width, game.height)
        self.exterior_draws = self.interior_draws = self.exterior_traversals = 0
        self.frame_ms = 0.0
        self.selection = None

    @property
    def context(self):
        return self.building.room.definition.identity if self.building else None

    def resize(self, window, width, height):
        self.size = width, height
        if width > 0 and height > 0:
            for room in self.rooms.values():
                room.camera.aspect = width / height
        self.game.renderer.resize(window, width, height)

    def finish_loads(self):
        for identity, future in tuple(self.futures.items()):
            if not future.done():
                continue
            del self.futures[identity]
            try:
                room = future.result()
                renderer = BuildingRenderer(room)
                camera = PedestrianCamera()
                if self.size[1]:
                    camera.aspect = self.size[0] / self.size[1]
                self.rooms[identity] = BuildingMode(room, renderer, camera)
                elapsed = (time.monotonic() - self.started) * 1000
                self.load_ms[identity] = round(elapsed, 1)
                LOG.info("Building %s loaded in %.1f ms", identity, elapsed)
            except Exception as error:
                self.failed[identity] = str(error)
                LOG.warning("Building preparation failed for %s: %s", identity, error)

    def select_exterior(self):
        control = self.game.player_control
        if control.mode is not ControlMode.ON_FOOT:
            return None
        eligible = [
            definition
            for definition in self.definitions.values()
            if door_target(control.pilot, definition.door_center, definition.reach, control.space)
            and sum(
                (control.pilot.position[i] - definition.door_center[i])
                * (definition.exit_position[i] - definition.door_center[i])
                for i in (0, 2)
            )
            > 0
        ]
        return min(
            eligible, key=lambda d: math.dist(control.pilot.position, d.door_center), default=None
        )

    def switch(self, identity, entering):
        if entering:
            self.normal.suspend()
            self.building = self.rooms[identity]
            self.building.activate()
            self.mode = Mode.BUILDING
        else:
            self.building.suspend()
            self.building = None
            self.mode = Mode.NORMAL
            self.normal.activate()
        print("PTC MODE " + json.dumps(self.diagnostics()), flush=True)

    def perform(self, identity, entering):
        control = self.game.player_control
        if entering:
            if identity in self.failed:
                control.message = f"Building unavailable · {self.failed[identity]}"
                self.pending = None
                return
            if identity not in self.rooms:
                return
            try:
                self.rooms[identity].renderer.prepare_actors()
            except Exception as error:
                self.failed[identity] = str(error)
                control.message = "Building renderer could not initialize"
                self.pending = None
                LOG.warning("Building actor initialization failed: %s", error)
                return
        if self.connection:
            if not self.connection.request_building(identity, entering):
                control.message = "Building transition unavailable"
                self.pending = None
            else:
                self.waiting = True
            return
        if not entering:
            position = self.definitions[identity].exit_position
            if (
                control.space.blocked(position)
                or abs(control.space.support(position, position[1]) - position[1]) > 0.05
            ):
                control.message = "Exterior door is blocked"
                self.pending = None
                return
            yaw = math.radians(self.definitions[identity].yaw + 90)
            control.pilot.restore_checkpoint(
                position, (math.sin(yaw), 0, math.cos(yaw)), (0, 0, 0), 0, "Idle", control.space
            )
            self.game.pedestrian_camera.begin(control.pilot)
        self.switch(identity, entering)
        self.pending = None

    def update(self, dt):
        self.frame_ms = dt * 1000
        self.finish_loads()
        if self.connection:
            if self.connection.failure is not None:
                raise ConnectionError(self.connection.failure)
            if outcome := self.connection.take_building_outcome():
                if self.pending and outcome["accepted"]:
                    self.switch(*self.pending)
                elif self.pending:
                    self.game.player_control.message = outcome["code"].replace("_", " ")
                self.waiting = False
                self.pending = None
                return
        if self.pending:
            if not self.waiting:
                self.perform(*self.pending)
            return
        if self.building:
            self.selection = (
                self.building.room.definition
                if door_target(
                    self.building.pilot,
                    self.building.room.door,
                    self.building.room.definition.reach,
                )
                else None
            )
        else:
            self.selection = self.select_exterior()
        if self.selection and self.game.input.inspect_pressed:
            self.pending = self.selection.identity, self.mode is Mode.NORMAL
            self.perform(*self.pending)
        elif self.building:
            self.building.update(min(dt, 0.1), self.game)
        else:
            self.normal.update(dt)

    def render(self):
        if not all(self.size):
            return
        if self.pending and self.pending[1] and not self.waiting:
            self.loading.render(self.size, time.monotonic() - self.started)
        elif self.building:
            self.interior_draws += self.building.render()
        else:
            self.normal.render(self.rooms)
            self.exterior_draws += 1
            self.exterior_traversals += 1

    def location_context(self):
        """Current mode scope for future world transactions."""
        return {
            "avatar": self.connection.avatar if self.connection else None,
            "location_type": "building" if self.building else "exterior",
            "building": self.context,
        }

    def diagnostics(self):
        return {
            "mode": self.mode.value,
            "building": self.context,
            "renderer": "BuildingRenderer" if self.building else "Renderer",
            "exterior_updates": self.normal.updates,
            "interior_updates": sum(room.updates for room in self.rooms.values()),
            "exterior_submissions": self.exterior_draws,
            "interior_submissions": self.interior_draws,
            "exterior_traversals": self.exterior_traversals,
            "objects": len(self.building.renderer.inside) + 2
            if self.building
            else len(self.game.world.scene.instances),
            "frame_ms": round(self.frame_ms, 2),
            "fps": round(1000 / self.frame_ms, 1) if self.frame_ms else 0,
            "building_load_ms": self.load_ms,
            "movement_messages": self.connection.published if self.connection else 0,
            "heartbeats": self.connection.ping_count if self.connection else 0,
        }

    def title(self):
        if self.pending:
            identity, entering = self.pending
            verb = "Entering" if entering else "Leaving"
            return f"{verb} {self.definitions[identity].name}…"
        target = (" | T · Exit" if self.building else " | T · Enter") if self.selection else ""
        context = (
            self.building.room.definition.name if self.building else self.game.renderer.camera.label
        )
        note = self.game.player_control.message
        if self.mode is Mode.NORMAL:
            test = getattr(self.game.world, "model_test", None)
            if test is not None:
                note += f" | MODEL {test.phase}"
        return (
            f"{self.game.title} | {self.mode.value} · {context}{target}"
            f" | {1000 / self.frame_ms if self.frame_ms else 0:.0f} FPS"
            + (f" | {note}" if note else "")
        )

    def close(self):
        for room in self.rooms.values():
            room.renderer.close()
        self.jobs.shutdown(wait=True, cancel_futures=True)
