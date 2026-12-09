"""Shared kinematics, bounded replay and ordered indoor input application."""

import math
import subprocess
import sys
import unittest

from distributed.interior import Interior, load_configuration
from distributed.protocol import ProtocolError
from distributed.reconciliation import PedestrianPrediction
from game.pedestrian import INDOOR, MAX_INPUT_STEPS, STEP, Intent, LevelSpace, State, step


class PedestrianTests(unittest.TestCase):
    def test_headless_imports(self):
        script = (
            "import sys; from game.pedestrian import State, Intent, step;"
            "assert not {'numpy','glfw','OpenGL'} & sys.modules.keys()"
        )
        subprocess.run([sys.executable, "-B", "-c", script], check=True)

    def test_policy_clear_floor_collision_and_turn(self):
        room = Interior(*load_configuration())
        state = State((1, room.space.height, -0.7), math.pi / 2, (3, 0, 0))
        space = LevelSpace(room.space.height)
        self.assertEqual(step(state, Intent(1), space), step(state, Intent(1), room.space, INDOOR))
        self.assertAlmostEqual(step(state, Intent(1), space).position[0] - 1, 0.025)
        idle = State((0, 0, 0), 0)
        self.assertGreater(step(idle, Intent(jump=True), LevelSpace(0)).position[1], 0)
        self.assertEqual(step(idle, Intent(jump=True), LevelSpace(0), INDOOR).position[1], 0)
        turn = step(idle, Intent(steer=1), LevelSpace(0))
        self.assertLess(turn.heading, 0)
        slide = step(idle, Intent(strafe=1), LevelSpace(0))
        self.assertLess(slide.position[0], 0)
        corner = LevelSpace(0, lambda start, end: end[0] <= 0 and end[1] <= 0)
        blocked = step(idle, Intent(advance=1, strafe=-1), corner, INDOOR)
        self.assertEqual(blocked.position, idle.position)

    def test_projected_furnishing_and_wall_block_continuous_walk(self):
        room = Interior(*load_configuration())
        for x, heading, expected in (
            (0.18, -math.pi / 2, -0.05907860100269319),
            (2.61, math.pi / 2, room.navigation.floor[1][0]),
        ):
            current = State((x, room.space.height, -0.7), heading)
            for _ in range(96):
                result = step(current, Intent(advance=1), room.space, INDOOR)
                self.assertTrue(room.navigation.clear(current.position[::2], result.position[::2]))
                current = result
            self.assertLess(abs(current.position[0] - expected), 0.03)
            self.assertEqual(current.velocity[0], 0)


class PredictionTests(unittest.TestCase):
    def setUp(self):
        self.room = Interior(*load_configuration())
        self.actor = self.room.enter("session", "grant", "avatar:kara", "female_pilot", 3)
        self.actor.point, self.actor.yaw = (1, -0.7), math.pi / 2
        self.predict = PedestrianPrediction()
        self.counter = 0
        self.snapshot()

    def snapshot(self):
        self.predict.reconcile(
            "world",
            self.room.frame_id,
            self.actor.wire(self.room.frame_id, self.room.space.height, 0),
            self.room.space,
        )

    def submit(self, packet):
        self.counter += 1
        self.room.command(
            "session",
            dict(
                type="interior_input",
                building=self.room.building,
                zone=self.room.zone,
                epoch=3,
                grant="grant",
                request=self.counter,
                **packet,
            ),
            0,
        )

    def advance(self, frames, samples=1, intent=Intent(advance=1)):
        for _ in range(frames):
            self.predict.advance(samples * STEP, intent, self.room.space)

    def test_coalesced_window_acknowledges_applied_steps_and_replays_suffix(self):
        self.advance(6)
        self.advance(6)
        self.submit(self.predict.batch())
        self.assertEqual(self.actor.applied_step, 0)
        self.room.tick(0, lambda _: True)
        self.assertEqual((self.actor.applied_step, self.actor.applied_tick), (6, 6))
        self.snapshot()
        self.assertEqual(len(self.predict.pending), 6)
        self.assertEqual(self.predict.max_correction, 0)
        self.submit(self.predict.batch())
        self.room.tick(0.05, lambda _: True)
        self.snapshot()
        self.assertEqual(self.actor.applied_step, 12)
        self.assertEqual(self.predict.state.position[::2], self.actor.point)
        self.assertFalse(self.predict.pending)

    def test_stall_is_bounded_and_hold_discards_old_movement(self):
        self.advance(80, intent=Intent(steer=0.5))
        self.assertEqual(len(self.predict.pending), MAX_INPUT_STEPS)
        self.assertGreater(self.predict.stalls, 0)
        delayed = self.predict.batch()
        self.actor.conversation_hold = True
        self.actor.fence_controls()
        self.room.touch(self.actor)
        self.snapshot()
        self.submit(delayed)
        self.assertFalse(self.actor.inputs or self.predict.pending)
        self.assertIsNone(self.predict.batch())
        self.actor.conversation_hold = False
        self.actor.fence_controls()
        self.room.touch(self.actor)
        self.snapshot()
        self.advance(2)
        self.submit(self.predict.batch())
        self.room.tick(0, lambda _: True)
        self.snapshot()
        self.assertEqual(self.actor.applied_step, 2)

    def test_variable_delay_and_stall_recover_without_clear_floor_correction(self):
        # A TCP-like ordered writer publishes latest full windows; the reader delivers
        # them in order after a stall, then resumes irregular 6–18 step delays.
        snapshots = []
        deliveries = []
        clock = 0
        for cycle in range(18):
            intent = Intent(advance=0, steer=0.35)
            self.advance(6, intent=intent)
            if packet := self.predict.batch():
                delay = 3 if cycle < 8 else cycle % 3 + 1
                due = max(clock + delay, deliveries[-1][0] if deliveries else clock)
                deliveries.append((due, packet))
            while deliveries and deliveries[0][0] <= clock:
                self.submit(deliveries.pop(0)[1])
            self.room.tick(clock * 0.05, lambda _: True)
            if cycle % 3 == 0:
                snapshots.append(
                    self.actor.wire(self.room.frame_id, self.room.space.height, clock * 50)
                )
            if snapshots and cycle % 4 == 0:
                row = snapshots.pop(0)
                self.predict.reconcile("world", self.room.frame_id, row, self.room.space)
            self.assertLessEqual(len(self.predict.pending), MAX_INPUT_STEPS)
            clock += 1
        for _, packet in deliveries:
            self.submit(packet)
        for _ in range(12):
            self.room.tick(clock * 0.05, lambda _: True)
        self.snapshot()
        self.assertEqual(self.predict.state.heading, self.actor.yaw)
        self.assertEqual(self.predict.corrections, 0)
        self.assertFalse(self.predict.pending)

    def test_correction_replays_eligible_suffix_and_snaps_in_one_sample(self):
        self.advance(12)
        self.submit(self.predict.batch())
        self.room.tick(0, lambda _: True)
        old = self.predict.state.position
        self.actor.point = (self.actor.point[0] - 0.1, self.actor.point[1])
        self.room.touch(self.actor)
        self.snapshot()
        self.assertEqual(self.predict.corrections, 1)
        self.assertAlmostEqual(self.predict.max_correction, 0.1)
        self.assertAlmostEqual(self.predict.state.position[0], old[0] - 0.1)
        self.assertEqual(len(self.predict.pending), 6)
        self.room.tick(0.05, lambda _: True)
        self.snapshot()
        self.assertEqual(self.predict.corrections, 1)
        self.assertEqual(self.predict.state.position[::2], self.actor.point)
        self.assertFalse(self.predict.pending)

    def test_rejects_gaps_and_forged_or_reordered_acknowledgment(self):
        with self.assertRaisesRegex(ProtocolError, "input window"):
            self.submit(dict(control_generation=1, first_step=3, inputs=[[1, 0, 0]]))
        self.advance(2)
        row = self.actor.wire(self.room.frame_id, self.room.space.height, 0)
        impossible = row | {"revision": row["revision"] + 1, "applied_step": 5, "applied_tick": 5}
        self.assertFalse(
            self.predict.reconcile("world", self.room.frame_id, impossible, self.room.space)
        )
        self.assertFalse(
            self.predict.reconcile(
                "world",
                self.room.frame_id,
                row | {"epoch": row["epoch"] - 1},
                self.room.space,
            )
        )
