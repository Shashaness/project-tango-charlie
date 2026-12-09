"""Own the application frame dispatch and canonical interior transitions."""

import json
import logging
import math
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from enum import Enum

import glfw
from OpenGL import GL

from distributed.conversation import DEFAULT_REACH
from engine.building_renderer import BuildingRenderer, LoadingScreen
from engine.conversation_panel import ConversationPanel
from engine.pedestrian_camera import PedestrianCamera
from game.building_definitions import BUILDINGS
from game.building_mode import BuildingMode, door_target, load_room
from game.building_package import package_for
from game.player_control import EYE_HEIGHT, ControlMode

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
        if self.connection is None and definitions is BUILDINGS and package_for() is not None:
            raise ValueError(
                "The authored building package requires an authenticated Arrival session"
            )
        self.definitions = definitions
        self.normal = NormalMode(game)
        self.mode = Mode.NORMAL
        self.building = None
        self.pending = None
        self.waiting = False
        self.jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="PTC building")
        self.started = time.monotonic()
        self.futures = {
            identity: self.jobs.submit(
                load_room, definition, authoritative=self.connection is not None
            )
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
        self.talk_target = None
        self.talk_notice = ("", 0.0)
        self.talk_trace = deque(maxlen=32)
        self.last_talk_target = None
        self.control_trace = deque(maxlen=64)
        self.last_control_state = None
        self.conversation = ConversationPanel(self.connection) if self.connection else None

    def install_conversation(self, window):
        panel = self.conversation
        if panel is None:
            return
        glfw.set_char_callback(window, panel.on_char)

        def key_event(window, key, scancode, action, mods):
            self.game.input.key_event(key, action, suspended=panel.focused)
            panel.on_key(window, key, scancode, action, mods)

        glfw.set_key_callback(window, key_event)
        glfw.set_mouse_button_callback(window, panel.on_mouse)

        def scroll(window, x, y):
            if panel.focused:
                panel.scroll_history(int(y))
            else:
                self.game.camera_input.on_scroll(window, x, y)

        glfw.set_scroll_callback(window, scroll)

    def poll_input(self, window):
        panel = self.conversation
        if panel is not None:
            if notice := panel.update():
                self.game.player_control.message = notice
                explanation = {
                    "Out of reach": "Move closer and face Bob",
                    "Interaction blocked": "Move to a clear spot near Bob",
                    "Scope changed": "Conversation ended after the room or reach changed",
                }.get(notice, notice)
                self.talk_notice = explanation, time.monotonic() + 3
                self.talk_trace.append({"event": "status", "reason": notice})
        focused = panel is not None and panel.focused
        self.game.input.poll(window, suspended=focused)
        if focused:
            self.game.camera_input.suspend()
        else:
            self.game.camera_input.poll(window, blocked_keys=self.game.input.quarantined)
        self.track_control(focused)

    def track_control(self, focused):
        if not self.building or not self.connection:
            self.last_control_state = None
            return
        prediction = self.building.prediction
        frame = self.connection.interior_snapshot()
        actor = (
            next((row for row in frame["occupants"] if row["id"] == self.connection.avatar), None)
            if frame
            else None
        )
        panel = self.conversation
        status = panel.state["status"] if panel.state else "opening" if panel.opening else "closed"
        state = (
            status,
            self.game.input.suspended,
            len(self.game.input.quarantined),
            prediction.key[-1] if prediction.key else None,
            actor["control_generation"] if actor else None,
            actor["held"] if actor else None,
        )
        previous = self.last_control_state
        if state != previous:
            restored = (
                previous and (previous[1] or previous[5]) and not focused and state[5] is False
            )
            self.control_trace.append(
                {
                    "event": "restored" if restored else "binding",
                    "session": state[0],
                    "input_suspended": state[1],
                    "quarantined_keys": state[2],
                    "client_generation": state[3],
                    "coordinator_generation": state[4],
                    "reserved": state[5],
                    "pending_steps": len(prediction.pending),
                    "applied_step": prediction.applied,
                }
            )
            self.last_control_state = state

    def choose_talk_target(self):
        if not self.connection or not self.building:
            return None
        frame = getattr(self.building, "room_sample", None) or self.connection.interior_snapshot()
        if frame is None:
            return None
        pilot = self.building.pilot
        bob_asset = self.building.room.definition.actor_asset.rsplit("/", 1)[-1].removesuffix(
            ".glb"
        )
        candidates = []
        for row in frame["occupants"]:
            if row["asset"] != bob_asset or row["activity"] in {"stopped", "conversing"}:
                continue
            target = list(getattr(self.building, "presented", {}).get(row["id"], row["position"]))
            target[1] += EYE_HEIGHT
            if door_target(pilot, target, DEFAULT_REACH):
                candidates.append(
                    (
                        math.dist(pilot.position, (target[0], target[1] - EYE_HEIGHT, target[2])),
                        row["id"],
                        row,
                    )
                )
        selected = min(candidates, default=(0, "", None))[2]
        if hasattr(self, "talk_trace"):
            identity = selected["id"] if selected else None
            if identity != self.last_talk_target:
                self.trace_target("selection", selected, frame)
                self.last_talk_target = identity
        return selected

    def trace_target(self, event, target, frame):
        if target is None:
            self.talk_trace.append({"event": event, "target": None})
            return
        self.talk_trace.append(
            {
                "event": event,
                "target": target["id"],
                "epoch": target["epoch"],
                "frame": frame["frame_id"],
                "snapshot_age_ms": max(0, self.connection.server_time_ms() - frame["time_ms"]),
                "bob_presented": tuple(
                    self.building.presented.get(target["id"], target["position"])
                ),
                "bob_latest": tuple(target["position"]),
                "kara_predicted": tuple(self.building.pilot.position),
                "kara_canonical": next(
                    (
                        tuple(row["position"])
                        for row in frame["occupants"]
                        if row["id"] == self.connection.avatar
                    ),
                    None,
                ),
            }
        )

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
                self.rooms[identity] = BuildingMode(room, renderer, camera, self.connection)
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
        eligible = []
        for definition in self.definitions.values():
            configured = package_for(definition.identity)
            plane = configured[0]["portal_plane"] if configured else definition.door_center
            if (
                door_target(control.pilot, definition.door_center, definition.reach, control.space)
                and sum(
                    (control.pilot.position[i] - plane[i])
                    * (definition.exit_position[i] - plane[i])
                    for i in (0, 2)
                )
                > 0
            ):
                eligible.append(definition)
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
        panel = self.conversation
        if self.building and panel is not None and panel.focused:
            self.building.update(min(dt, 0.1), self.game, paused=True)
            return
        if self.building:
            self.building.update(min(dt, 0.1), self.game)
        self.talk_target = self.choose_talk_target()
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
        if self.talk_target and self.selection and self.game.input.object_next_pressed:
            self._prefer_door = not getattr(self, "_prefer_door", False)
        if not self.selection:
            self._prefer_door = False
        if self.talk_target and getattr(self, "_prefer_door", False):
            self.talk_target = None
        if self.talk_target and self.game.input.inspect_pressed:
            self.trace_target("request", self.talk_target, self.building.room_sample)
            panel.open(self.talk_target)
        elif self.selection and self.game.input.inspect_pressed:
            self.pending = self.selection.identity, self.mode is Mode.NORMAL
            self.perform(*self.pending)
        elif not self.building:
            self.normal.update(dt)

    def render(self):
        if not all(self.size):
            return
        if self.pending and self.pending[1] and not self.waiting:
            self.loading.render(self.size, time.monotonic() - self.started)
        elif self.building:
            self.interior_draws += self.building.render()
            panel = getattr(self, "conversation", None)
            if panel is not None and panel.focused:
                panel.render(self.size)
            else:
                notice, expires = getattr(self, "talk_notice", ("", 0))
                text = (
                    notice
                    if time.monotonic() < expires
                    else ("T — Talk to Bob" if getattr(self, "talk_target", None) else "")
                )
                if text:
                    renderer = self.game.renderer
                    renderer.hud.render_control_prompt(renderer.shader, text)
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
        if self.talk_target:
            target = " | T — Talk to Bob"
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
        if self.conversation is not None:
            self.conversation.close()
        for room in self.rooms.values():
            room.renderer.close()
        self.jobs.shutdown(wait=True, cancel_futures=True)
