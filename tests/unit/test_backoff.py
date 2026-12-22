"""Unit tests for reconnect backoff."""
import unittest

from src.reconnect_backoff import ReconnectBackoff, next_reconnect_delay


class FixedJitter:
    """Deterministic rng: uniform(-j, j) -> fraction * j."""

    def __init__(self, fraction):
        self.fraction = fraction

    def uniform(self, _low, high):
        return self.fraction * high


class NextDelayTests(unittest.TestCase):
    def test_exponential_growth_without_jitter(self):
        rng = FixedJitter(0.0)
        delays = [next_reconnect_delay(a, rng) for a in range(1, 8)]
        self.assertEqual(delays, [5, 10, 20, 40, 60, 60, 60])

    def test_jitter_stays_within_bounds(self):
        low = FixedJitter(-1.0)  # -20%
        high = FixedJitter(1.0)  # +20%
        self.assertAlmostEqual(next_reconnect_delay(1, low), 4.0)
        self.assertAlmostEqual(next_reconnect_delay(1, high), 6.0)
        self.assertAlmostEqual(next_reconnect_delay(3, low), 16.0)
        self.assertAlmostEqual(next_reconnect_delay(3, high), 24.0)

    def test_never_exceeds_cap_even_with_positive_jitter(self):
        self.assertEqual(next_reconnect_delay(10, FixedJitter(1.0)), 60)
        self.assertLessEqual(next_reconnect_delay(50, FixedJitter(1.0)), 60)

    def test_zero_and_negative_attempts_are_treated_as_first(self):
        self.assertEqual(next_reconnect_delay(0, FixedJitter(0.0)), 5)
        self.assertEqual(next_reconnect_delay(-3, FixedJitter(0.0)), 5)


class ReconnectBackoffTests(unittest.TestCase):
    def test_delays_increase_on_consecutive_failures(self):
        backoff = ReconnectBackoff(rng=FixedJitter(0.0))
        self.assertEqual(
            [backoff.next_delay() for _ in range(5)],
            [5, 10, 20, 40, 60],
        )
        self.assertEqual(backoff.attempt, 5)

    def test_stable_session_resets_backoff(self):
        backoff = ReconnectBackoff(rng=FixedJitter(0.0))
        backoff.next_delay()
        backoff.next_delay()
        self.assertTrue(backoff.record_session(300))
        self.assertEqual(backoff.attempt, 0)
        self.assertEqual(backoff.next_delay(), 5)

    def test_short_session_keeps_backoff(self):
        backoff = ReconnectBackoff(rng=FixedJitter(0.0))
        backoff.next_delay()
        self.assertFalse(backoff.record_session(299))
        self.assertEqual(backoff.attempt, 1)
        self.assertEqual(backoff.next_delay(), 10)

    def test_explicit_reset(self):
        backoff = ReconnectBackoff(rng=FixedJitter(0.0))
        backoff.next_delay()
        backoff.reset()
        self.assertEqual(backoff.attempt, 0)


if __name__ == "__main__":
    unittest.main()
