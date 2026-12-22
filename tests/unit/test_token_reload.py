"""Unit tests for the read-only access-token reloader."""
import unittest

from src.token_reload import ReadOnlyTokenReloader


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeTokenManager:
    def __init__(self, tokens=None, readonly=True):
        self.tokens = tokens
        self.readonly = readonly
        self.reads = 0

    def load_stored_tokens(self):
        self.reads += 1
        return self.tokens


class Recorder:
    def __init__(self):
        self.applied = []

    def __call__(self, token):
        self.applied.append(token)


class ReadOnlyTokenReloaderTests(unittest.TestCase):
    def _make(self, tokens, readonly=True, current=None):
        clock = FakeClock()
        manager = FakeTokenManager(tokens=tokens, readonly=readonly)
        recorder = Recorder()
        reloader = ReadOnlyTokenReloader(
            manager,
            recorder,
            current_token=current,
            ttl_seconds=60,
            clock=clock,
        )
        return reloader, manager, recorder, clock

    def test_disabled_in_production(self):
        reloader, manager, recorder, _ = self._make(
            {"access_token": "new"}, readonly=False
        )
        self.assertFalse(reloader.enabled)
        self.assertFalse(reloader.ensure_fresh(force=True))
        self.assertEqual(manager.reads, 0)
        self.assertEqual(recorder.applied, [])

    def test_applies_new_token_from_storage(self):
        reloader, manager, recorder, _ = self._make({"access_token": "new"})
        self.assertTrue(reloader.ensure_fresh())
        self.assertEqual(recorder.applied, ["new"])
        self.assertEqual(manager.reads, 1)

    def test_does_not_apply_identical_token(self):
        reloader, _, recorder, _ = self._make(
            {"access_token": "same"}, current="same"
        )
        self.assertFalse(reloader.ensure_fresh())
        self.assertEqual(recorder.applied, [])

    def test_ttl_skips_storage_reads(self):
        reloader, manager, recorder, clock = self._make({"access_token": "a"})
        self.assertTrue(reloader.ensure_fresh())
        clock.advance(10)
        self.assertFalse(reloader.ensure_fresh())
        self.assertEqual(manager.reads, 1)

    def test_reload_after_ttl_when_token_changed(self):
        reloader, manager, recorder, clock = self._make({"access_token": "a"})
        self.assertTrue(reloader.ensure_fresh())
        manager.tokens = {"access_token": "b"}
        clock.advance(61)
        self.assertTrue(reloader.ensure_fresh())
        self.assertEqual(recorder.applied, ["a", "b"])
        self.assertEqual(manager.reads, 2)

    def test_force_reload_bypasses_ttl(self):
        reloader, manager, recorder, _ = self._make({"access_token": "a"})
        self.assertTrue(reloader.ensure_fresh())
        manager.tokens = {"access_token": "b"}
        self.assertTrue(reloader.force_reload())
        self.assertEqual(recorder.applied, ["a", "b"])

    def test_no_tokens_in_storage(self):
        reloader, _, recorder, _ = self._make(None)
        self.assertFalse(reloader.ensure_fresh())
        self.assertEqual(recorder.applied, [])

    def test_stored_tokens_never_come_from_env(self):
        # The reloader asks for durable storage only; a fake manager that only
        # implements load_stored_tokens() is enough to prove that.
        reloader, _, recorder, _ = self._make({"access_token": "db-only"})
        reloader.ensure_fresh()
        self.assertEqual(recorder.applied, ["db-only"])


if __name__ == "__main__":
    unittest.main()
