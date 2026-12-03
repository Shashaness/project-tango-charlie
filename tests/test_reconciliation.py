import unittest

from distributed.protocol import ProtocolError, message, validate
from distributed.reconciliation import HISTORY_LIMIT, PredictionHistory, binding
from distributed.world import initial_motion
from tools.check_reconciliation import PROFILES, trial

SCOPE = dict(world_instance="world", object_id="avatar", epoch=2, session="session")


def checkpoint(sequence=3, **overrides):
    return message(
        "motion_correction",
        **(
            SCOPE
            | dict(
                disposition="rejected",
                sequence=sequence,
                tick=sequence,
                accepted_sequence=0,
                accepted_tick=0,
                revision=1,
                correction="token",
                state=initial_motion([0, 0, 0], [0, 0, 0, 1]),
            )
            | overrides
        ),
    )


class ReconciliationTests(unittest.TestCase):
    def test_stale_binding_and_duplicate_correction(self):
        history = PredictionHistory()
        history.record({"sequence": 3, "tick": 3}, (0, 1, False, False, 0))
        expected = binding(SCOPE)
        for overrides in (
            {"world_instance": "other-world"},
            {"object_id": "other-avatar"},
            {"epoch": 1},
            {"session": "other-session"},
            {"sequence": 4},
            {"tick": 4},
        ):
            self.assertFalse(history.receive(checkpoint(**overrides), expected))
        self.assertTrue(history.receive(checkpoint(), expected))
        self.assertFalse(history.receive(checkpoint(), expected))
        self.assertEqual(len(history.sent), 0)

    def test_bounded_history_can_recover_after_eviction(self):
        history = PredictionHistory()
        for sequence in range(1, HISTORY_LIMIT + 6):
            history.record({"sequence": sequence, "tick": sequence}, None)
        self.assertEqual(len(history.sent), HISTORY_LIMIT)
        self.assertEqual(history.exhausted, 5)
        self.assertTrue(history.receive(checkpoint(1), binding(SCOPE)))
        self.assertEqual(len(history.sent), 0)

    def test_cumulative_ack_and_checkpoint_schema(self):
        history = PredictionHistory()
        for n in (1, 2, 3, 4):
            history.record({"sequence": n, "tick": n * 6}, None)
        ack = message(
            "motion_ack",
            **SCOPE,
            sequence=3,
            tick=18,
            disposition="accepted",
            accepted_sequence=3,
            accepted_tick=18,
            revision=4,
        )
        self.assertTrue(history.receive(validate(ack), binding(SCOPE)))
        self.assertEqual(len(history.sent), 1)
        self.assertFalse(history.receive(ack, binding(SCOPE)))
        with self.assertRaises(ProtocolError):
            validate(checkpoint(accepted_tick=1))
        with self.assertRaises(ProtocolError):
            validate(ack | {"state": {}})

    def test_ordered_impairment_recovers_through_800_ms_hold(self):
        for delays in PROFILES:
            with self.subTest(delays=delays):
                result = trial(*delays)
                self.assertTrue(result["synchronized"], result)
                self.assertGreater(result["accepted"], 100, result)
                self.assertEqual(result["rejected"], int(delays[-1] == 800), result)
