"""Unit tests for the deploy-safe shutdown handler (ticket 025)."""
import unittest

from src.shutdown import SECOND_SIGNAL_EXIT_CODE, ShutdownState


class FakeClock:
    def __init__(self, start=100.0):
        self.now = start
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class BusyProbe:
    """Simulates a refresh running for a fixed number of polls."""

    def __init__(self, busy_polls):
        self.remaining = busy_polls
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.remaining > 0:
            self.remaining -= 1
            return True
        return False


class ShutdownFlagTests(unittest.TestCase):
    def test_starts_not_shutting_down(self):
        self.assertFalse(ShutdownState().is_shutting_down())

    def test_begin_is_idempotent(self):
        state = ShutdownState()
        state.begin()
        state.begin()
        self.assertTrue(state.is_shutting_down())

    def test_wait_returns_true_when_shutdown_has_started(self):
        state = ShutdownState()
        state.begin()
        self.assertTrue(state.wait(60))

    def test_wait_times_out_when_nothing_happens(self):
        self.assertFalse(ShutdownState().wait(0.01))


class WaitForIdleTests(unittest.TestCase):
    def test_without_a_probe_it_is_idle_immediately(self):
        self.assertTrue(ShutdownState().wait_for_idle())

    def test_idle_probe_returns_true(self):
        self.assertTrue(ShutdownState(lambda: False).wait_for_idle())

    def test_a_running_refresh_is_waited_for(self):
        clock = FakeClock()
        probe = BusyProbe(busy_polls=3)
        state = ShutdownState(
            probe, timeout=10.0, clock=clock, sleep=clock.sleep
        )
        self.assertTrue(state.wait_for_idle())
        self.assertEqual(clock.slept, [0.25] * 3)

    def test_a_stuck_refresh_times_out(self):
        clock = FakeClock()
        state = ShutdownState(
            lambda: True, timeout=1.0, clock=clock, sleep=clock.sleep
        )
        self.assertFalse(state.wait_for_idle())
        # 1.0 s timeout polled every 0.25 s
        self.assertEqual(clock.slept, [0.25] * 4)


class SignalHandlerTests(unittest.TestCase):
    def test_first_signal_drains_then_exits_zero(self):
        codes = []
        state = ShutdownState(lambda: False, exit_func=codes.append)
        state.handle_signal(15)
        self.assertEqual(codes, [0])
        self.assertTrue(state.is_shutting_down())

    def test_first_signal_exits_zero_even_with_a_stuck_refresh(self):
        codes = []
        clock = FakeClock()
        state = ShutdownState(
            lambda: True,
            timeout=0.5,
            exit_func=codes.append,
            clock=clock,
            sleep=clock.sleep,
        )
        state.handle_signal(15)
        self.assertEqual(codes, [0])

    def test_second_signal_exits_immediately_with_130(self):
        codes = []
        state = ShutdownState(lambda: False, exit_func=codes.append)
        state.handle_signal(15)
        state.handle_signal(15)
        self.assertEqual(codes, [0, SECOND_SIGNAL_EXIT_CODE])


if __name__ == "__main__":
    unittest.main()
