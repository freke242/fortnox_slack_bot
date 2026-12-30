"""Unit tests for the cross-process rotation lock (ticket 027)."""
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path

from src.token_manager import (
    ROTATION_LOCK_KEY,
    RotationLockUnavailable,
    TokenManager,
    should_adopt_stored,
)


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


class FakeLockCursor:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=None):
        self.conn.statements.append((" ".join(sql.split()), params))
        if self.conn.fail_on_acquire:
            raise RuntimeError("connection to server was lost")

    def fetchone(self):
        sql = self.conn.statements[-1][0]
        if "pg_try_advisory_lock" in sql:
            return (self.conn.granted,)
        if "pg_advisory_unlock" in sql:
            return (True,)
        raise AssertionError(f"unexpected query: {sql}")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeLockConn:
    """A dedicated lock connection: grants or refuses the advisory lock."""

    def __init__(self, granted=True, fail_on_acquire=False):
        self.granted = granted
        self.fail_on_acquire = fail_on_acquire
        self.statements = []
        self.closed = False
        self.autocommit = False

    def cursor(self, **kwargs):
        return FakeLockCursor(self)

    def close(self):
        self.closed = True

    @property
    def sql(self):
        return [statement for statement, _ in self.statements]


def make_manager(
    db=None, *, readonly=False, storage_type="database", lock_factory=None
):
    manager = TokenManager.__new__(TokenManager)
    manager.file_lock = threading.Lock()
    manager.storage_type = storage_type
    manager.readonly = readonly
    manager.token_file = Path("/tmp/never-used.json")
    manager._db = db or FakeDB()
    manager._lock_factory = lock_factory or FakeLockConn
    return manager


class SharedAdvisoryLock:
    """A process-wide advisory lock shared by several fake connections."""

    def __init__(self):
        self._lock = threading.Lock()

    def try_acquire(self):
        return self._lock.acquire(blocking=False)

    def release(self):
        self._lock.release()


class SharedLockCursor(FakeLockCursor):
    def execute(self, sql, params=None):
        self.conn.statements.append((" ".join(sql.split()), params))
        if "pg_try_advisory_lock" in sql:
            self.conn.granted = self.conn.shared.try_acquire()
        elif "pg_advisory_unlock" in sql:
            self.conn.shared.release()
            self.conn.granted = True
        else:
            raise AssertionError(f"unexpected query: {sql}")

    def fetchone(self):
        return (self.conn.granted,)


class SharedLockConn(FakeLockConn):
    def __init__(self, shared):
        super().__init__()
        self.shared = shared

    def cursor(self, **kwargs):
        return SharedLockCursor(self)


class RotationGuardTests(unittest.TestCase):
    def test_two_processes_cannot_refresh_at_the_same_time(self):
        shared = SharedAdvisoryLock()
        first = make_manager(lock_factory=lambda: SharedLockConn(shared))
        second = make_manager(lock_factory=lambda: SharedLockConn(shared))

        with first.rotation_guard(wait_seconds=0) as first_acquired:
            self.assertTrue(first_acquired)
            with second.rotation_guard(wait_seconds=0) as second_acquired:
                self.assertFalse(second_acquired)

        with second.rotation_guard(wait_seconds=0) as second_retry:
            self.assertTrue(second_retry)

    def test_acquires_and_releases_the_advisory_lock(self):
        conn = FakeLockConn(granted=True)
        manager = make_manager(lock_factory=lambda: conn)

        with manager.rotation_guard(wait_seconds=0) as acquired:
            self.assertTrue(acquired)
            self.assertFalse(conn.closed)

        try_query, try_params = conn.statements[0]
        self.assertIn("pg_try_advisory_lock", try_query)
        self.assertEqual(try_params, (ROTATION_LOCK_KEY,))
        unlock_query, unlock_params = conn.statements[1]
        self.assertIn("pg_advisory_unlock", unlock_query)
        self.assertEqual(unlock_params, (ROTATION_LOCK_KEY,))
        self.assertTrue(conn.closed)

    def test_releases_the_lock_when_the_caller_raises(self):
        conn = FakeLockConn(granted=True)
        manager = make_manager(lock_factory=lambda: conn)

        with self.assertRaises(ValueError):
            with manager.rotation_guard(wait_seconds=0):
                raise ValueError("refresh blew up")

        self.assertIn("pg_advisory_unlock", conn.sql[-1])
        self.assertTrue(conn.closed)

    def test_returns_false_when_another_process_holds_the_lock(self):
        conn = FakeLockConn(granted=False)
        manager = make_manager(lock_factory=lambda: conn)

        with manager.rotation_guard(wait_seconds=0) as acquired:
            self.assertFalse(acquired)

        self.assertEqual(conn.sql, ["SELECT pg_try_advisory_lock(%s)"])
        self.assertTrue(conn.closed)

    def test_fails_closed_when_postgres_is_unreachable(self):
        def unavailable():
            raise RuntimeError("connection refused")

        manager = make_manager(lock_factory=unavailable)
        with self.assertRaises(RotationLockUnavailable):
            with manager.rotation_guard(wait_seconds=0):
                pass

    def test_fails_closed_when_the_lock_query_errors(self):
        conn = FakeLockConn(fail_on_acquire=True)
        manager = make_manager(lock_factory=lambda: conn)

        with self.assertRaises(RotationLockUnavailable):
            with manager.rotation_guard(wait_seconds=0):
                pass
        self.assertTrue(conn.closed)

    def test_read_only_never_opens_a_lock_connection(self):
        def must_not_connect():
            raise AssertionError("read-only mode must not lock")

        manager = make_manager(readonly=True, lock_factory=must_not_connect)
        with manager.rotation_guard(wait_seconds=0) as acquired:
            self.assertTrue(acquired)

    def test_file_storage_never_locks(self):
        def must_not_connect():
            raise AssertionError("file storage must not lock")

        manager = make_manager(
            storage_type="file", lock_factory=must_not_connect
        )
        with manager.rotation_guard(wait_seconds=0) as acquired:
            self.assertTrue(acquired)


class ReadVersionTests(unittest.TestCase):
    def test_returns_tokens_and_the_row_version(self):
        row = ("access-1", "refresh-1", "2026-12-30 10:00:00")
        manager = make_manager(FakeDB(row=row))

        tokens, updated_at = manager.read_tokens_with_updated_at()

        self.assertEqual(
            tokens, {"access_token": "access-1", "refresh_token": "refresh-1"}
        )
        self.assertEqual(updated_at, "2026-12-30 10:00:00")

    def test_missing_row_is_empty(self):
        manager = make_manager(FakeDB(row=None))
        self.assertEqual(manager.read_tokens_with_updated_at(), (None, None))

    def test_database_error_is_empty(self):
        manager = make_manager(FakeDB(fail=True))
        self.assertEqual(manager.read_tokens_with_updated_at(), (None, None))


class ShouldAdoptTests(unittest.TestCase):
    def test_a_changed_version_means_another_rotation(self):
        self.assertTrue(should_adopt_stored("v1", "v2"))

    def test_the_same_version_is_our_own_read(self):
        self.assertFalse(should_adopt_stored("v1", "v1"))

    def test_missing_current_version_is_not_an_adoption(self):
        self.assertFalse(should_adopt_stored("v1", None))

    def test_first_read_in_a_fresh_process_adopts(self):
        self.assertTrue(should_adopt_stored(None, "v1"))


if __name__ == "__main__":
    unittest.main()
