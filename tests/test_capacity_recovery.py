"""The qualification generator applies the same resume barrier as a client."""

import contextlib
import io
import unittest

from tools.check_network_capacity import run


class CapacityRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_injected_recovery_resumes_authoritative_motion(self):
        with contextlib.redirect_stdout(io.StringIO()):
            result = await run(1, 6, inject_recovery=True)
        self.assertEqual(result["motion_rejections"], 1)
        (recovery,) = result["recoveries"][0]["events"]
        self.assertLess(recovery["accepted_sequence"], recovery["rejected_sequence"])
        self.assertLess(recovery["received"], recovery["restored"])
        self.assertLess(recovery["restored"], recovery["resume_sent"])
        self.assertGreater(recovery["first_accepted_sequence"], recovery["accepted_sequence"])
        self.assertLess(recovery["recovery_ms"], 5000)
        self.assertEqual(result["final"]["recovery_completed"], 1)
        self.assertEqual(result["final"]["sessions"], 0)
