import math
import unittest
from copy import deepcopy

from distributed.protocol import ProtocolError
from distributed.validation import InvalidMotion, prepare_states
from distributed.world import PILOT_ASSET, Registry
from tools.check_movement_acceptance import trial


class GameplayAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.registry = Registry(clock=lambda: self.now)
        self.pilot = self.registry.register("pilot", PILOT_ASSET, 0)

    def update(self, **changes):
        state = self.pilot.state | {"sequence": self.pilot.state["sequence"] + 1} | changes
        return self.registry.update("pilot", self.pilot.identity, state, self.pilot.epoch, "active")

    def test_invalid_motion_is_atomic(self):
        self.now += 0.05
        x, y, z = self.pilot.state["position"]
        for changes in (
            {"tick": 6, "position": [x, y, z + 5]},
            {"tick": 6, "linear_velocity": [0, 0, 6.1]},
            {"tick": 1, "linear_velocity": [0, 0, 6]},
            {"tick": 6, "linear_velocity": [0, 0, 6]},
            {"tick": 6, "linear_velocity": [0, -5, 0]},
            {"tick": 6, "orientation": [1, 0, 0, 0]},
            {"tick": 6, "orientation": [0, 1, 0, 0]},
            {"tick": 6, "angular_velocity": [0, math.pi, 0]},
            {"tick": 1000, "position": [x, y, z + 1]},
        ):
            with self.subTest(changes=changes):
                snapshot = deepcopy(self.registry.snapshot()), self.pilot.motion_budget
                with self.assertRaises(InvalidMotion):
                    self.update(**changes)
                self.assertEqual((self.registry.snapshot(), self.pilot.motion_budget), snapshot)
        self.update(tick=6, position=[x, y, z + 0.05], linear_velocity=[0, 0, 1])
        self.assertEqual(self.pilot.state["sequence"], 1)

    def test_idle_credit_is_bounded_and_same_tick_cannot_move(self):
        self.now += 10
        x, y, z = self.pilot.state["position"]
        with self.assertRaises(InvalidMotion):
            self.update(tick=1200, position=[x, y, z + 2])
        self.update(tick=1200)
        with self.assertRaises(InvalidMotion):
            self.update(tick=1200, position=[x, y + 0.001, z])
        for offset in range(1, 7):
            self.update(tick=1200 + 6 * offset, position=[x, y, z + 0.02 * offset])
        with self.assertRaises(InvalidMotion):
            self.update(tick=1242, position=[x, y, z + 0.14])

    def test_ordered_delayed_delivery(self):
        for args in ((0, 0, 0), (65, 35, 180), (120, 55, 240)):
            with self.subTest(args=args):
                result = trial(*args)
                self.assertEqual(result["accepted"], 100, result)

    def test_group_rollback_and_stale_revision(self):
        registry = self.registry
        members = ("hangar-jeep", "trolley")
        objects = registry.set_group("fixture", members, "pilot")
        epoch = objects[0].epoch
        before = deepcopy(registry.snapshot())
        states = {obj.identity: obj.state | {"sequence": 1} for obj in objects}
        for invalid_states, revision in (
            (states, registry.revision - 1),
            ({members[0]: states[members[0]]}, registry.revision),
            (states | {members[-1]: {}}, registry.revision),
        ):
            with self.assertRaises(ProtocolError):
                registry.update_group(
                    "pilot", "fixture", epoch, invalid_states, expected_revision=revision
                )
            self.assertEqual(registry.snapshot(), before)

        def attached(candidates):
            if candidates[members[0]]["position"] != candidates[members[1]]["position"]:
                raise ProtocolError("Fixture attachment does not match", "group_relationship")

        with self.assertRaisesRegex(ProtocolError, "attachment"):
            registry.update_group(
                "pilot", "fixture", epoch, states, validate_relationships=attached
            )
        self.assertEqual(registry.snapshot(), before)
        registry.update_group("pilot", "fixture", epoch, states)
        with self.assertRaises(ProtocolError):
            registry.update_group("pilot", "fixture", epoch, states)

    def test_transaction_policy_failure_cannot_change_earlier_candidate(self):
        objects = [self.registry.objects[name] for name in ("hangar-jeep", "trolley")]
        before = deepcopy(self.registry.snapshot())
        revision = self.registry.revision

        def validate(obj, candidate):
            if obj.identity == "trolley":
                raise ProtocolError("Fixture owner denied transition", "unauthorized")
            candidate["sequence"] = 1

        states = {obj.identity: obj.state for obj in objects}
        with self.assertRaises(ProtocolError):
            prepare_states(objects, states, revision, revision, validate)
        self.assertEqual(self.registry.snapshot(), before)
