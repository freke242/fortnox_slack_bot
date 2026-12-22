"""Unit tests for bounded startup token-refresh retries."""
import unittest

from src.startup_refresh import attempt_startup_refresh


class Log:
    def __init__(self):
        self.lines = []

    def info(self, msg):
        self.lines.append(("info", msg))

    def warning(self, msg):
        self.lines.append(("warning", msg))

    def error(self, msg):
        self.lines.append(("error", msg))


class Sequence:
    """Callable returning scripted results, tracking calls."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if not self.results:
            return False
        return self.results.pop(0)


DEAD = object()


class AttemptStartupRefreshTests(unittest.TestCase):
    def _run(self, results, delays=(30, 60, 120)):
        refresh = Sequence(results)
        sleeps = []
        alerts = []
        log = Log()
        ok = attempt_startup_refresh(
            refresh,
            token_dead=DEAD,
            alert=lambda: alerts.append(1),
            sleep=sleeps.append,
            log=log,
            delays=delays,
        )
        return ok, refresh, sleeps, alerts, log

    def test_success_on_first_attempt(self):
        ok, refresh, sleeps, alerts, _ = self._run([True])
        self.assertTrue(ok)
        self.assertEqual(refresh.calls, 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(alerts, [])

    def test_transient_failure_then_success(self):
        ok, refresh, sleeps, alerts, _ = self._run([False, True])
        self.assertTrue(ok)
        self.assertEqual(refresh.calls, 2)
        self.assertEqual(sleeps, [30])
        self.assertEqual(alerts, [1])

    def test_all_attempts_fail(self):
        ok, refresh, sleeps, alerts, log = self._run([False, False, False, False])
        self.assertFalse(ok)
        self.assertEqual(refresh.calls, 4)
        self.assertEqual(sleeps, [30, 60, 120])
        self.assertEqual(alerts, [1])
        self.assertTrue(any(level == "error" for level, _ in log.lines))

    def test_dead_token_does_not_retry(self):
        ok, refresh, sleeps, alerts, log = self._run([DEAD, True])
        self.assertFalse(ok)
        self.assertEqual(refresh.calls, 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(alerts, [1])
        self.assertTrue(any("permanently" in msg for _, msg in log.lines))

    def test_becoming_dead_stops_retries(self):
        ok, refresh, sleeps, alerts, _ = self._run([False, DEAD, True])
        self.assertFalse(ok)
        self.assertEqual(refresh.calls, 2)
        self.assertEqual(sleeps, [30])
        self.assertEqual(alerts, [1])


if __name__ == "__main__":
    unittest.main()
