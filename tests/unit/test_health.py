"""Unit tests for the health endpoint."""
import json
import threading
import unittest
import urllib.error
import urllib.request

from src.health import HealthState, create_server, status_code


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class HealthStateTests(unittest.TestCase):
    def test_starts_degraded(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        payload = state.snapshot()
        self.assertEqual(payload["status"], "degraded")
        self.assertFalse(payload["socket_connected"])
        self.assertEqual(status_code(payload), 503)

    def test_connected_is_ok(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        state.set_socket_connected(True)
        payload = state.snapshot()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(status_code(payload), 200)
        self.assertIsNotNone(payload["last_session_established"])

    def test_disconnect_goes_back_to_degraded(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        state.set_socket_connected(True)
        state.set_socket_connected(False)
        self.assertEqual(status_code(state.snapshot()), 503)

    def test_session_time_only_stamped_on_connect_edge(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        state.set_socket_connected(True)
        first = state.last_session_established
        state.set_socket_connected(True)
        self.assertEqual(first, state.last_session_established)

    def test_uptime_comes_from_injected_clock(self):
        clock = FakeClock()
        state = HealthState(start_time=100.0, clock=clock)
        clock.now = 160.0
        self.assertEqual(state.snapshot()["uptime_seconds"], 60)

    def test_refresh_timing_is_recorded_and_max_is_kept(self):
        state = HealthState(
            start_time=0.0, clock=FakeClock(), refresh_timeout_ms=45000
        )
        state.mark_token_refresh(request_ms=218, save_ms=3, total_ms=221)
        payload = state.snapshot()
        self.assertEqual(payload["last_refresh_ms"], 221)
        self.assertEqual(payload["last_save_ms"], 3)
        self.assertEqual(payload["refresh_timeout_ms"], 45000)
        self.assertEqual(payload["max_refresh_ms"], 221)

        state.mark_token_refresh(request_ms=100, save_ms=2, total_ms=102)
        payload = state.snapshot()
        self.assertEqual(payload["last_refresh_ms"], 102)
        self.assertEqual(payload["max_refresh_ms"], 221)

    def test_refresh_without_measurements_leaves_timings_unset(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        state.mark_token_refresh()
        payload = state.snapshot()
        self.assertIsNone(payload["last_refresh_ms"])
        self.assertIsNone(payload["max_refresh_ms"])
        self.assertIsNotNone(payload["last_token_refresh"])

    def test_payload_has_no_secret_fields(self):
        state = HealthState(start_time=0.0, clock=FakeClock())
        state.set_socket_connected(True)
        keys = set(state.snapshot())
        self.assertEqual(
            keys,
            {
                "status",
                "version",
                "socket_connected",
                "last_session_established",
                "last_token_refresh",
                "last_token_reload",
                "last_refresh_ms",
                "max_refresh_ms",
                "last_save_ms",
                "refresh_timeout_ms",
                "uptime_seconds",
            },
        )


class HealthEndpointTests(unittest.TestCase):
    def setUp(self):
        self.state = HealthState(start_time=0.0, clock=FakeClock())
        try:
            self.server = create_server(self.state, port=0, host="127.0.0.1")
        except OSError as e:
            self.skipTest(f"cannot bind loopback socket: {e}")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.01),
            daemon=True,
        )
        self.thread.start()

    def tearDown(self):
        if getattr(self, "server", None) is not None:
            self.server.shutdown()
            self.server.server_close()

    def _get(self, path):
        url = f"http://127.0.0.1:{self.port}{path}"
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_healthz_503_while_disconnected(self):
        code, body = self._get("/healthz")
        self.assertEqual(code, 503)
        self.assertEqual(json.loads(body)["status"], "degraded")

    def test_healthz_200_after_connect(self):
        self.state.set_socket_connected(True)
        code, body = self._get("/healthz")
        self.assertEqual(code, 200)
        payload = json.loads(body)
        self.assertTrue(payload["socket_connected"])

    def test_unknown_path_is_404(self):
        code, _ = self._get("/nope")
        self.assertEqual(code, 404)

    def test_root_status_page(self):
        code, body = self._get("/")
        self.assertEqual(code, 503)
        self.assertIn("Fortnox Slack Bot", body)


if __name__ == "__main__":
    unittest.main()
