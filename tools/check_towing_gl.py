"""Exercise Arrival towing in OpenGL using a disposable campaign and a copied save."""

import argparse
import math
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

import glfw
import numpy as np
from OpenGL import GL

from engine.game import Game
from engine.renderer import Renderer
from game.arrival import open_campaign
from game.equipment import Location, Slot
from game.player_control import ControlMode
from game.towing import CouplingState
from tools.check_character_gl import look
from tools.check_transformation_gl import capture


class Course:
    def __init__(self, game, output):
        self.game = game
        self.output = output
        self.scene = game.campaign.objects
        self.coupling = self.scene.coupling
        self.jeep = self.coupling.driver
        self.command = game.input

    def step(self, throttle=0, steer=0, brake=False):
        self.command.pilot_advance = throttle
        self.command.pilot_strafe = steer
        self.command.fire_gun = brake
        self.game.update(1 / 30)

    def draw(self, label=None, focus=None, offset=(8, 5, -8)):
        renderer = self.game.renderer
        if focus is None:
            focus = (self.jeep.position + self.coupling.trailer.position) / 2
        look(renderer.camera, focus, np.asarray(offset))
        renderer.render()
        if GL.glGetError() != GL.GL_NO_ERROR:
            raise RuntimeError(f"OpenGL error while drawing {label}")
        if label:
            capture(self.output / f"{label}.png")

    def brake(self):
        for _ in range(180):
            self.step(brake=True)
            if abs(self.jeep.speed) < 0.001:
                return
        raise AssertionError("Jeep failed to stop")

    def assert_latched(self):
        assert self.coupling.state is CouplingState.LATCHED, self.coupling.rejection
        a, b = self.coupling.endpoints()
        assert np.linalg.norm(a[:3, 3] - b[:3, 3]) < 0.001

    def fresh_spawn(self):
        self.step()
        obj = self.scene.objects["trolley"]
        path, matrix, sdk = next(row for row in self.scene.visual_rows() if row[2])
        center = np.mean(self.scene.towable.bounds(), axis=0)
        assert path.name == "ATAT_773.glb" and sdk
        assert self.scene.visible(obj) and self.scene.towable.identity == "trolley"
        np.testing.assert_allclose(center[[0, 2]], (383, 4480))
        np.testing.assert_allclose(matrix[:3, :3], np.eye(3) * 5)
        assert self.scene.towable.heading == 0
        assert len(self.scene.tow_wheel_ids) == 4
        assert len(self.scene.towable.collision_boxes()) == 6
        assert self.scene.occupying(Slot.INSTALLED) == "battery_original"
        self.draw("00-fresh-atat", center, (9, 6, -10))
        assert (path, True) in self.game.renderer.object_models
        print(f"Fresh {obj.identity}: X={center[0]:.3f}, Z={center[2]:.3f}, heading=000")

    def stage_capture(self):
        control = self.game.player_control
        pilot = control._pilot
        # Stage the actor and replacement battery in this disposable campaign.
        pilot.position[:] = (379, 0, 4477)
        self.step()

        def use(identity, action, event):
            events, message = self.scene.interact(
                identity, self.scene.actor, pilot, control.space, 0, (), action=action
            )
            assert events and events[0].type == event, message

        use("trolley", "INSPECT", "ENTITY_INSPECTED")
        use("trolley_battery_bay", "REMOVE BATTERY", "COMPONENT_REMOVED")
        self.scene._transfer("battery_original", Location(Slot.WORLD), position=(360, 0.305, 4440))
        self.scene._transfer("battery_a", self.scene.hand)
        use("trolley_battery_bay", "INSTALL BATTERY", "COMPONENT_INSTALLED")
        _, receiver = self.coupling.endpoints()
        jeep = self.jeep
        jeep.position[:] = receiver[:3, 3] - self.coupling.tow_anchor.matrix[:3, 3] + (0, 0, 0.25)
        jeep.heading = 0
        jeep.place(self.game.world.ground)
        door = jeep.anchor("Exit.L")
        control._pilot.position[:] = (door[0], 0, door[2])
        if control.mode is ControlMode.AIRCRAFT:
            control.mode = ControlMode.ON_FOOT
            control.pilot = control._pilot
        self.command.interact_pressed = True
        self.step()
        self.command.interact_pressed = False
        assert control.mode is ControlMode.GROUND_VEHICLE, control.message
        self.command.collision_debug_pressed = True
        self.step()
        self.command.collision_debug_pressed = False
        assert self.coupling.state is CouplingState.ACQUIRING
        self.draw("01-acquiring")
        for _ in range(160):
            self.step()
            if self.coupling.state is CouplingState.LATCHED:
                break
        self.assert_latched()

    def release_parking_brake(self):
        if self.jeep.parking_brake:
            self.command.toggle_parking_brake = True
            self.step()
            self.command.toggle_parking_brake = False

    def circle(self, steering, label):
        yaw = 0
        for frame in range(850):
            heading = self.jeep.heading
            self.step(0.35, steering)
            yaw += math.remainder(self.jeep.heading - heading, math.tau)
            assert not (self.jeep.rejection or self.coupling.rejection), (
                self.jeep.rejection,
                self.coupling.rejection,
            )
            if frame % 25 == 0:
                self.draw()
            if abs(yaw) >= math.tau:
                break
        assert abs(yaw) >= math.tau, yaw
        self.assert_latched()
        self.draw(label)
        self.brake()
        print(f"{label}: {math.degrees(yaw):.1f} degrees, {frame + 1} frames")


@contextmanager
def course(window, path, output):
    game = Game(campaign=open_campaign(path), enemy_count=0)
    renderer = Renderer(
        game.world,
        game.player_vehicle,
        game.camera,
        game.flight_controller.fcc,
        game.combat,
        object_scene=game.campaign.objects,
    )
    game.renderer = renderer
    try:
        renderer.initialize()
        renderer.resize(window, 1280, 720)
        yield Course(game, output)
    finally:
        renderer.close()
        game.world.terrain.dataset.close()


def clear_course(run):
    run.stage_capture()
    run.release_parking_brake()
    before = run.jeep.position.copy()
    for frame in range(105):
        run.step(0.45)
        if frame % 20 == 0:
            run.draw()
    straight = np.linalg.norm(run.jeep.position - before)
    assert straight > 6, straight
    run.brake()
    battery = run.scene.battery_matrix()
    run.draw("02-battery-and-proxies", battery[:3, 3], (-4.5, 2.7, -3.3))
    run.circle(0.65, "03-left-circle")
    run.circle(-0.65, "04-right-circle")
    before = run.jeep.position.copy()
    for _ in range(75):
        run.step(-0.4)
    assert np.linalg.norm(run.jeep.position - before) > 2
    run.assert_latched()
    run.brake()
    for _ in range(130):
        a, b = run.coupling.endpoints()
        if run.coupling.alignment(a, b) < math.radians(5):
            break
        run.step(0.35)
    run.brake()
    # Release, leave capture range to rearm, then back onto the same aligned socket.
    run.command.coupling_release_pressed = True
    run.step()
    run.command.coupling_release_pressed = False
    assert run.coupling.state is CouplingState.DISCONNECTED
    for _ in range(36):
        run.step(0.45)
    run.brake()
    assert not run.coupling.inhibited
    for _ in range(160):
        gap = np.linalg.norm(
            run.coupling.endpoints()[0][:3, 3] - run.coupling.endpoints()[1][:3, 3]
        )
        if gap <= 0.55:
            run.brake()
            break
        run.step(-0.2)
    for _ in range(270):
        run.step()
        if run.coupling.state is CouplingState.LATCHED:
            break
    run.assert_latched()
    run.draw("05-reconnected")
    print(f"Clear course: straight tow {straight:.2f} m, reverse, brake, release and reacquire")


def obstacle_approach(run):
    run.command.collision_debug_pressed = True
    run.step()
    run.command.collision_debug_pressed = False
    run.assert_latched()
    run.draw("06-original-save")
    run.release_parking_brake()
    for frame in range(320):
        run.step(0.45, -0.65)
        if frame % 20 == 0:
            run.draw()
        if run.coupling.rejection:
            break
    reason = run.coupling.rejection
    assert reason and reason[:2] == ("obstacle", "crane_support_3137"), reason
    assert run.jeep.speed == 0
    run.draw("07-crane-support-rejection", reason[4].center - (0, 3.6, 0), (10, 7, -7))
    run.game.campaign.save(run.game)
    print(f"Saved rejected maneuver at frame {frame + 1}: {reason[:4]}")


def obstacle_escape(run):
    run.command.collision_debug_pressed = True
    run.step()
    run.command.collision_debug_pressed = False
    run.assert_latched()
    run.release_parking_brake()
    before = run.coupling.trailer.position.copy()
    for frame in range(50):
        run.step(-0.50, -0.65)
        if frame % 15 == 0:
            run.draw()
        distance = np.linalg.norm(run.coupling.trailer.position - before)
        if distance > 1.40:
            break
    assert distance > 1.40, (distance, run.coupling.rejection)
    assert not (run.jeep.rejection or run.coupling.rejection)
    run.assert_latched()
    run.draw("08-escaped-after-resume", np.array((324, 1.4, 4497)), (10, 7, -7))
    print(f"After resume: trolley reversed {distance:.2f} m with latch intact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("save", type=Path, help="Existing obstructed Arrival campaign to copy")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if not glfw.init():
        raise RuntimeError("GLFW initialization failed")
    window = None
    try:
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, glfw.TRUE)
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        window = glfw.create_window(1280, 720, "ATAT-773 verification", None, None)
        if not window:
            raise RuntimeError("OpenGL context creation failed")
        glfw.make_context_current(window)
        print(GL.glGetString(GL.GL_VERSION).decode(), GL.glGetString(GL.GL_RENDERER).decode())
        with tempfile.TemporaryDirectory(prefix="ptc-towing-gl-") as folder:
            root = Path(folder)
            fresh = root / "new.json"
            with course(window, fresh, args.output) as run:
                run.fresh_spawn()
                clear_course(run)
                run.game.campaign.save(run.game)
            with course(window, fresh, args.output) as run:
                run.step()
                run.assert_latched()
                assert run.scene.occupying(Slot.INSTALLED) == "battery_a"
                run.draw("05b-fresh-resumed")
                print("Fresh schema 6 save restored with ATAT-773 latched and powered")
            copied = root / "obstructed.json"
            shutil.copyfile(args.save, copied)
            with course(window, copied, args.output) as run:
                obstacle_approach(run)
            with course(window, copied, args.output) as run:
                obstacle_escape(run)
    finally:
        if window is not None:
            glfw.destroy_window(window)
        glfw.terminate()


if __name__ == "__main__":
    main()
