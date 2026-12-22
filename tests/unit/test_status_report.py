"""Unit tests for the /bot status formatter (no Slack, no network)."""
import unittest

from src.status_report import format_status, format_timestamp, format_uptime


class TestFormatUptime(unittest.TestCase):
    def test_seconds_minutes_hours_days(self):
        self.assertEqual(format_uptime(0), "0s")
        self.assertEqual(format_uptime(42), "42s")
        self.assertEqual(format_uptime(65), "1m 5s")
        self.assertEqual(format_uptime(3 * 3600 + 12 * 60), "3h 12m")
        self.assertEqual(format_uptime(2 * 86400 + 5 * 3600), "2d 5h")

    def test_negative_and_missing_values_are_clamped(self):
        self.assertEqual(format_uptime(-10), "0s")
        self.assertEqual(format_uptime(None), "0s")


class TestFormatTimestamp(unittest.TestCase):
    def test_iso_is_compacted(self):
        self.assertEqual(
            format_timestamp("2026-12-22T09:28:21+00:00"),
            "2026-12-22 09:28:21Z",
        )

    def test_microseconds_are_dropped(self):
        self.assertEqual(
            format_timestamp("2026-12-22T08:43:16.622055+00:00"),
            "2026-12-22 08:43:16Z",
        )

    def test_none_uses_never(self):
        self.assertEqual(format_timestamp(None), "aldrig")
        self.assertEqual(format_timestamp(None, never="never"), "never")


class TestFormatStatus(unittest.TestCase):
    def snapshot(self, connected=True):
        return {
            "status": "ok" if connected else "degraded",
            "socket_connected": connected,
            "last_session_established": "2026-12-22T09:28:21+00:00",
            "last_token_refresh": None,
            "last_token_reload": "2026-12-22T09:31:53+00:00",
            "uptime_seconds": 3 * 3600,
        }

    def test_connected_readonly_status(self):
        text = format_status(
            self.snapshot(),
            version="1.0.1",
            environment="staging",
            branch="staging",
            commit="f542479abcdef",
            storage_mode="read-only",
            storage_backend="Postgres",
            admin_target="U09NMKF60CD",
            now="2026-12-22T12:40:00+00:00",
        )
        self.assertIn("🟢", text)
        self.assertIn("ansluten", text)
        self.assertIn("Uptime: 3h 0m", text)
        self.assertIn("read-only · Postgres", text)
        self.assertIn("senast läst 2026-12-22 09:31:53Z", text)
        self.assertIn("avstängd", text)
        self.assertIn("`U09NMKF60CD`", text)
        self.assertIn("commit `f542479`", text)
        self.assertIn("v1.0.1", text)
        self.assertIn("Kontrollerad: 2026-12-22 12:40:00Z", text)

    def test_disconnected_production_status(self):
        text = format_status(
            self.snapshot(connected=False),
            environment="production",
            storage_mode="read/write",
            storage_backend="Postgres",
            admin_target=None,
            refresh_interval_minutes=50,
        )
        self.assertIn("🔴", text)
        self.assertIn("**nere**", text)
        self.assertIn("var 50:e minut", text)
        self.assertIn("aldrig", text)  # no refresh recorded yet
        self.assertIn("inte konfigurerat", text)

    def test_refresh_duration_is_shown_when_measured(self):
        snapshot = self.snapshot()
        snapshot["last_token_refresh"] = "2026-12-22T09:33:12+00:00"
        snapshot["last_refresh_ms"] = 218
        snapshot["max_refresh_ms"] = 1234
        text = format_status(snapshot, refresh_interval_minutes=50)
        self.assertIn(
            "senast 2026-12-22 09:33:12Z (218 ms, max 1.2 s)", text
        )

    def test_refresh_duration_is_omitted_before_the_first_refresh(self):
        text = format_status(self.snapshot(), refresh_interval_minutes=50)
        self.assertIn("senast aldrig", text)
        self.assertNotIn("(0 ms", text)

    def test_single_sample_does_not_repeat_the_max(self):
        snapshot = self.snapshot()
        snapshot["last_token_refresh"] = "2026-12-22T09:33:12+00:00"
        snapshot["last_refresh_ms"] = 218
        snapshot["max_refresh_ms"] = 218
        text = format_status(snapshot, refresh_interval_minutes=50)
        self.assertIn("(218 ms)", text)
        self.assertNotIn("max", text)

    def test_version_line_is_omitted_when_unknown(self):
        text = format_status({}, version=None)
        self.assertNotIn("vNone", text)

    def test_minimal_snapshot_does_not_raise(self):
        text = format_status({})
        self.assertIn("fortnox_bot", text)
        self.assertIn("Uptime: 0s", text)


if __name__ == "__main__":
    unittest.main()
