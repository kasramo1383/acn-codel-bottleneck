"""Clock deadlines and thread-safe first-reason cancellation behavior."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
import time
import unittest
from unittest.mock import patch

from netbench.core.runtime import CancellationFlag, SystemClock

class SystemClockTests(unittest.TestCase):
    """Check real timestamps and deterministic absolute-deadline waiting."""

    def test_monotonic_uses_system_clock(self):
        """Monotonic seconds share the standard-library time domain."""
        clock = SystemClock()
        before = time.monotonic()
        observed = clock.monotonic()
        self.assertLessEqual(before, observed)
        self.assertLessEqual(observed, time.monotonic())

    def test_utc_now_is_aware_utc(self):
        """Wall-clock timestamps are current and explicitly UTC."""
        before = datetime.now(timezone.utc)
        observed = SystemClock().utc_now()
        self.assertEqual(observed.tzinfo, timezone.utc)
        self.assertLessEqual(before, observed)
        self.assertLessEqual(observed, datetime.now(timezone.utc))

    def test_elapsed_deadline_does_not_sleep(self):
        """Past and exactly-current deadlines return immediately."""
        for deadline in (9.0, 10.0):
            with self.subTest(deadline=deadline):
                with patch.object(SystemClock, "monotonic", return_value=10.0):
                    with patch("netbench.core.runtime.time.sleep") as sleep:
                        SystemClock().wait_until(deadline)
                sleep.assert_not_called()

    def test_wait_rechecks_deadline_after_early_wakeup(self):
        """An early wakeup waits only for the remaining monotonic time."""
        with patch.object(SystemClock, "monotonic", side_effect=[10, 12, 15]):
            with patch("netbench.core.runtime.time.sleep") as sleep:
                SystemClock().wait_until(15)
        self.assertEqual([call.args for call in sleep.call_args_list], [(5,), (3,)])

    def test_nonfinite_deadline_is_rejected(self):
        """Invalid deadlines cannot cause an unbounded or undefined wait."""
        for deadline in (float("nan"), float("inf"), -float("inf")):
            with self.subTest(deadline=deadline):
                with patch("netbench.core.runtime.time.sleep") as sleep:
                    with self.assertRaises(ValueError):
                        SystemClock().wait_until(deadline)
                sleep.assert_not_called()

class CancellationFlagTests(unittest.TestCase):
    """Check initial state, immutable first reasons, and concurrent access."""

    def test_initial_state(self):
        """A new flag has no cancellation request or reason."""
        flag = CancellationFlag()
        self.assertFalse(flag.cancelled)
        self.assertIsNone(flag.reason)

    def test_first_reason_wins(self):
        """Repeated cancellation preserves even absent or empty first reasons."""
        for reason in (None, "", "manual stop"):
            with self.subTest(reason=reason):
                flag = CancellationFlag()
                if reason is None:
                    flag.cancel()
                else:
                    flag.cancel(reason)
                flag.cancel("later reason")
                self.assertTrue(flag.cancelled)
                self.assertEqual(flag.reason, reason)

    def test_public_properties_are_read_only(self):
        """Plugins cannot assign cancellation state or reason directly."""
        flag = CancellationFlag()
        for name, value in (("cancelled", True), ("reason", "changed")):
            with self.subTest(name=name):
                with self.assertRaises(AttributeError):
                    setattr(flag, name, value)

    def test_concurrent_cancellation_preserves_winning_reason(self):
        """Competing callers all observe one reason that later calls cannot erase."""
        flag = CancellationFlag()
        reasons = [f"worker-{index}" for index in range(8)]
        barrier = Barrier(len(reasons))

        def cancel(reason):
            barrier.wait(timeout=5)
            flag.cancel(reason)
            return flag.cancelled, flag.reason

        with ThreadPoolExecutor(max_workers=len(reasons)) as executor:
            observations = list(executor.map(cancel, reasons))
        winner = flag.reason
        self.assertIn(winner, reasons)
        self.assertEqual(observations, [(True, winner)] * len(reasons))
        flag.cancel("later reason")
        self.assertEqual(flag.reason, winner)

if __name__ == "__main__":
    unittest.main()
