"""Open-room camera choices and per-character locomotion presentation."""

import math
import unittest
from unittest.mock import Mock

import numpy as np

from distributed.interior import Interior, load_configuration
from distributed.reconciliation import PedestrianPrediction
from engine.building_renderer import BuildingRenderer
from engine.pedestrian_camera import PedestrianCamera
from game.building_definitions import BOBS_OVEN
from game.building_mode import load_room
from game.pedestrian import INDOOR, STEP, Intent, LevelSpace, State, step
from game.player_control import EYE_HEIGHT, Pilot


class CameraTests(unittest.TestCase):
    def test_room_obstruction_policy_preserves_zoom_and_physical_wall(self):
        room = Interior(*load_configuration())
        x_edge = room.navigation.floor[1][0]
        camera = PedestrianCamera(BOBS_OVEN.camera_obstruction)
        pilot = Pilot((x_edge - 0.01, room.space.height, -0.7), (-1, 0, 0))
        furniture_or_wall = Mock()
        furniture_or_wall.camera_distance.side_effect = AssertionError("camera sweep invoked")
        camera.begin(pilot)
        for yaw in np.linspace(-math.pi, math.pi, 24):
            camera.orbit_yaw = yaw
            camera.observe(pilot, furniture_or_wall, STEP)
            eye = pilot.position + (0, EYE_HEIGHT, 0)
            self.assertAlmostEqual(np.linalg.norm(eye - camera.position), 4.5)
        for scroll, limit in ((-100, 8), (100, 0)):
            camera.orbit_zoom(scroll)
            self.assertEqual(camera.orbit_distance, limit)
            camera.observe(pilot, furniture_or_wall, 2)
            self.assertAlmostEqual(np.linalg.norm(eye - camera.position), limit, places=8)
        physical = State(tuple(pilot.position), math.pi / 2, (3, 0, 0))
        self.assertEqual(
            step(physical, Intent(advance=1), room.space, INDOOR).position, physical.position
        )

    def test_exterior_obstruction_still_contracts_then_eases_back(self):
        pilot = Pilot((0, 0, 0), (0, 0, 1))
        camera = PedestrianCamera()
        space = Mock()
        space.camera_distance.return_value = 0.4
        camera.observe(pilot, space, STEP)
        self.assertAlmostEqual(camera._distance, 0.4)
        self.assertEqual(camera.orbit_distance, 4.5)
        space.camera_distance.return_value = 4.5
        camera.observe(pilot, space, STEP)
        self.assertGreater(camera._distance, 0.4)
        self.assertLess(camera._distance, 4.5)


class AnimationTests(unittest.TestCase):
    def test_predicted_and_exterior_clips_for_all_walk_axes_and_hold(self):
        for advance, strafe in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            with self.subTest(advance=advance, strafe=strafe):
                pilot = Pilot((0, 0, 0), (0, 0, 1))
                outside = Mock()
                outside.support.return_value = 0
                outside.blocked.return_value = False
                prediction = PedestrianPrediction()
                prediction.state = State((0, 0, 0), 0)
                room = LevelSpace(0)
                pilot.update(STEP, outside, advance, strafe=strafe)
                prediction.advance(STEP, Intent(advance=advance, strafe=strafe), room)
                self.assertEqual((pilot.clip, prediction.clip), ("Walk", "Walk"))
                # Render may outpace physics. A partial step keeps the existing clip.
                prediction.advance(STEP / 2, Intent(advance=advance, strafe=strafe), room)
                self.assertEqual(prediction.clip, "Walk")
                prediction.advance(STEP, Intent(advance=advance, strafe=strafe), room, paused=True)
                self.assertEqual(prediction.clip, "Idle")
                prediction.held = True
                prediction.advance(STEP, Intent(advance=advance, strafe=strafe), room)
                self.assertEqual(prediction.clip, "Idle")

    def test_blocked_and_stationary_prediction_remain_idle(self):
        prediction = PedestrianPrediction()
        prediction.state = State((0, 0, 0), 0)
        wall = LevelSpace(0, lambda start, end: end == (0, 0))
        prediction.advance(STEP, Intent(strafe=1), wall)
        self.assertEqual(prediction.clip, "Idle")
        prediction.advance(STEP, Intent(), wall)
        self.assertEqual(prediction.clip, "Idle")

    def test_room_playback_advances_feet_and_keeps_actor_clocks_separate(self):
        asset = load_room(BOBS_OVEN).player
        renderer = BuildingRenderer.__new__(BuildingRenderer)
        renderer.actor_playback = {}
        renderer.animate("kara", asset, "Walk", STEP)
        before = asset.semantic_joints["Foot.L"].world_matrix.copy()
        renderer.animate("guest", asset, "Idle", STEP)
        for _ in range(12):
            renderer.animate("kara", asset, "Walk", STEP)
        after = asset.semantic_joints["Foot.L"].world_matrix.copy()
        self.assertGreater(np.linalg.norm(before - after), 0.01)
        self.assertAlmostEqual(renderer.actor_playback["kara"].time, 13 * STEP)
        self.assertAlmostEqual(renderer.actor_playback["guest"].time, STEP)
        renderer.animate("kara", asset, "Idle", STEP)
        self.assertAlmostEqual(renderer.actor_playback["kara"].time, STEP)
        self.assertAlmostEqual(renderer.actor_playback["kara"]._fade_duration, 0.12)
        renderer.reset_actor_playback()
        self.assertFalse(renderer.actor_playback)

    def test_exterior_run_acceleration_and_jump_match_established_values(self):
        space = Mock()
        space.support.return_value = 0
        space.blocked.return_value = False
        pilot = Pilot((0, 0, 0), (0, 0, 1))
        pilot.update(STEP, space, 1, run=True)
        self.assertAlmostEqual(pilot.velocity[2], 6 * (-math.expm1(-18 * STEP)))
        pilot.update(1 - STEP, space, 1, run=True)
        self.assertAlmostEqual(pilot.velocity[2], 6, places=5)
        self.assertEqual(pilot.clip, "Run")
        jumper = Pilot((0, 0, 0), (0, 0, 1))
        peak = 0
        for index in range(150):
            jumper.update(STEP, space, 0, jump=index == 0)
            peak = max(peak, jumper.position[1])
            if jumper.grounded:
                break
        self.assertAlmostEqual(peak, 1.3566)
        self.assertEqual(index + 1, 127)
