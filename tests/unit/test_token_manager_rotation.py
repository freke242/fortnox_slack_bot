"""Unit tests for the crash-safe rotation marker (ticket 019)."""
import threading
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.token_manager import TokenManager, marker_is_stale


class FakeCursor:
    def __init__(self, log, row=None):
        self.log = log
        self._row = row

    def execute(self, sql, params=None):
        self.log.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self._row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeConn:
    def __init__(self, log, row=None):
        self.log = log
        self.row = row

    def cursor(self, **kwargs):
        return FakeCursor(self.log, self.row)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FakeDB:
    """Context-manager factory recording SQL; optionally failing."""

    def __init__(self, row=None, fail=False):
        self.log = []
        self.row = row
        self.fail = fail

    def __call__(self):
        log, row, fail = self.log, self.row, self.fail

        @contextmanager
        def connection():
            if fail:
                raise RuntimeError("database unavailable")
            yield FakeConn(log, row)

        return connection()

    @property
    def statements(self):
        return [sql for sql, _ in self.log]


def make_manager(db, readonly=False, storage_type="database"):
    """Build a TokenManager without touching env, files or a real database."""
    manager = TokenManager.__new__(TokenManager)
    manager.file_lock = threading.Lock()
    manager.storage_type = storage_type
    manager.readonly = readonly
    manager.token_file = Path("/tmp/never-used.json")
    manager._db = db
    return manager


class MarkerIsStaleTests(unittest.TestCase):
    def test_recent_pending_is_normal(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        marker = {"state": "pending", "started_at": now - timedelta(seconds=5)}
        self.assertFalse(marker_is_stale(marker, timeout_seconds=45, now=now))

    def test_old_pending_is_suspicious(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        marker = {"state": "pending", "started_at": now - timedelta(minutes=10)}
        self.assertTrue(marker_is_stale(marker, timeout_seconds=45, now=now))

    def test_done_marker_is_never_stale(self):
        marker = {
            "state": "done",
            "started_at": datetime(2020, 1, 1, tzinfo=timezone.utc),
        }
        self.assertFalse(marker_is_stale(marker, timeout_seconds=45))

    def test_naive_and_iso_timestamps_are_handled(self):
        now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(marker_is_stale(
            {"state": "pending", "started_at": datetime(2026, 12, 22, 11, 0)},
            timeout_seconds=45, now=now,
        ))
        self.assertTrue(marker_is_stale(
            {"state": "pending", "started_at": "2026-12-22T11:00:00Z"},
            timeout_seconds=45, now=now,
        ))

    def test_missing_marker_is_not_stale(self):
        self.assertFalse(marker_is_stale(None, timeout_seconds=45))
        self.assertFalse(
            marker_is_stale({"state": "pending"}, timeout_seconds=45)
        )


class RotationMarkerTests(unittest.TestCase):
    def test_pending_is_written_before_the_rotation(self):
        db = FakeDB()
        manager = make_manager(db)
        token = "refresh-token-value"
        self.assertTrue(manager.mark_rotation_pending(token, reason="scheduled"))

        self.assertEqual(len(db.log), 1)
        sql, params = db.log[0]
        self.assertIn("INSERT INTO fortnox_token_rotation", sql)
        self.assertIn("'pending'", sql)
        self.assertEqual(params[2], "scheduled")
        # Only a truncated hash is recorded, never the token itself.
        self.assertEqual(len(params[0]), 12)
        self.assertNotIn(token, str(params))

    def test_a_failed_marker_write_fails_closed(self):
        manager = make_manager(FakeDB(fail=True))
        self.assertFalse(manager.mark_rotation_pending("token"))
        self.assertFalse(manager.mark_rotation_done())

    def test_read_only_mode_never_writes(self):
        db = FakeDB()
        manager = make_manager(db, readonly=True)
        self.assertTrue(manager.mark_rotation_pending("token"))
        self.assertTrue(manager.mark_rotation_done())
        self.assertEqual(db.log, [])

    def test_file_storage_skips_the_marker(self):
        db = FakeDB()
        manager = make_manager(db, storage_type="file")
        self.assertTrue(manager.mark_rotation_pending("token"))
        self.assertEqual(db.log, [])

    def test_done_updates_the_single_row(self):
        db = FakeDB()
        manager = make_manager(db)
        self.assertTrue(manager.mark_rotation_done())
        sql, _ = db.log[0]
        self.assertIn("UPDATE fortnox_token_rotation", sql)
        self.assertIn("state = 'done'", sql)
        self.assertIn("WHERE id = 1", sql)

    def test_stale_pending_marker_is_returned(self):
        now = datetime.now(timezone.utc)
        row = ("pending", now - timedelta(minutes=5), None, "abc123", "web", "startup")
        manager = make_manager(FakeDB(row=row))
        marker = manager.get_stale_rotation_marker(45)
        self.assertIsNotNone(marker)
        self.assertEqual(marker["state"], "pending")
        self.assertEqual(marker["host"], "web")
        self.assertEqual(marker["old_token_sha256"], "abc123")

    def test_recent_or_done_marker_is_not_reported(self):
        now = datetime.now(timezone.utc)
        recent = ("pending", now, None, None, "web", "scheduled")
        self.assertIsNone(
            make_manager(FakeDB(row=recent)).get_stale_rotation_marker(45)
        )
        done = ("done", now - timedelta(minutes=5), now, None, "web", "scheduled")
        self.assertIsNone(
            make_manager(FakeDB(row=done)).get_stale_rotation_marker(45)
        )

    def test_missing_row_is_none(self):
        manager = make_manager(FakeDB(row=None))
        self.assertIsNone(manager.get_rotation_marker())

    def test_table_creation_includes_the_marker(self):
        db = FakeDB()
        manager = make_manager(db)
        manager._init_database()
        self.assertIn("fortnox_token_rotation", db.statements[0])


if __name__ == "__main__":
    unittest.main()
