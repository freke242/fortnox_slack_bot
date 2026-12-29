"""Unit tests for the Socket Mode watchdog decision logic."""
import os
import unittest
from unittest import mock

from src import socket_watchdog as sw


class FakeStopEvent:
    """Stop event driven by a fixed number of polls."""

    def __init__(self, max_waits):
        self.max_waits = max_waits
        self.waits = 0

    def wait(self, _timeout):
        self.waits += 1
        return self.waits > self.max_waits


class FakeClock:
    """Monotonic clock that advances one poll interval per reading."""

    def __init__(self, step):
        self.step = step
        self.now = 0.0

    def __call__(self):
        self.now += self.step
        return self.now


class IsExpiredTests(unittest.TestCase):
    def test_never_expired_when_connected_since_is_none(self):
        self.assertFalse(sw.is_expired(None, 10_000, threshold=180))

    def test_boundary_is_inclusive(self):
        self.assertFalse(sw.is_expired(0.0, 179.999, threshold=180))
        self.assertTrue(sw.is_expired(0.0, 180.0, threshold=180))

    def test_expired_after_threshold(self):
        self.assertTrue(sw.is_expired(0.0, 240.0, threshold=180))


class ThresholdTests(unittest.TestCase):
    def test_default_threshold(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(sw.threshold_seconds(), 180)

    def test_env_override(self):
        with mock.patch.dict(os.environ, {sw.THRESHOLD_ENV: "30"}):
            self.assertEqual(sw.threshold_seconds(), 30)

    def test_rejects_values_below_the_minimum(self):
        with mock.patch.dict(os.environ, {sw.THRESHOLD_ENV: "1"}):
            self.assertEqual(sw.threshold_seconds(), 180)

    def test_rejects_garbage(self):
        with mock.patch.dict(os.environ, {sw.THRESHOLD_ENV: "soon"}):
            self.assertEqual(sw.threshold_seconds(), 180)

    def test_explicit_value_wins(self):
        with mock.patch.dict(os.environ, {sw.THRESHOLD_ENV: "30"}):
            self.assertEqual(sw.threshold_seconds("45"), 45)


class RunWatchdogTests(unittest.TestCase):
    def _run(self, connected_sequence, polls, threshold=180, poll_seconds=15):
        exits = []
        stuck = []

        def get_connected():
            return connected_sequence.pop(0)

        clock = FakeClock(poll_seconds)
        sw.run_watchdog(
            get_connected,
            lambda down_for: stuck.append(down_for),
            FakeStopEvent(polls),
            poll_seconds=poll_seconds,
            threshold=threshold,
            exit_code=42,
            clock=clock,
            exit_func=lambda code: exits.append(code),
        )
        return exits, stuck

    def test_wedged_socket_calls_the_restart_action_once(self):
        # 12 polls * 15s = 180s, the first expired poll.
        exits, stuck = self._run([False] * 20, polls=20)
        self.assertEqual(exits, [42])
        self.assertEqual(len(stuck), 1)
        self.assertGreaterEqual(stuck[0], 180)

    def test_healthy_idle_socket_never_exits(self):
        exits, stuck = self._run([True] * 100, polls=100)
        self.assertEqual(exits, [])
        self.assertEqual(stuck, [])

    def test_recovery_resets_the_timer(self):
        # Down for 120s, up once, then down again: never 180s continuously.
        sequence = [False] * 8 + [True] + [False] * 11
        exits, _ = self._run(sequence, polls=len(sequence))
        self.assertEqual(exits, [])

    def test_probe_exception_counts_as_disconnected(self):
        exits = []
        stop = FakeStopEvent(20)

        def get_connected():
            raise RuntimeError("probe failed")

        sw.run_watchdog(
            get_connected,
            lambda _down_for: None,
            stop,
            poll_seconds=30,
            threshold=60,
            clock=FakeClock(30),
            exit_func=lambda code: exits.append(code),
        )
        self.assertEqual(exits, [42])


if __name__ == "__main__":
    unittest.main()
