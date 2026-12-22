"""
Minimal, dependency-free health endpoint.

The bot is Socket Mode only, so nothing listens on ``$PORT`` and Railway (or
any monitor) cannot tell a wedged socket from a healthy idle bot. This module
serves ``GET /healthz`` with a small JSON snapshot and a matching status code.

It deliberately exposes no tokens, environment values or internals.
"""
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logger = logging.getLogger(__name__)

DEFAULT_PORT = 3000


def _utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class HealthState:
    """Thread-safe status shared between the bot and the HTTP server."""

    def __init__(self, start_time=None, clock=time.monotonic, version=None,
                 refresh_timeout_ms=None):
        self._clock = clock
        self._lock = threading.Lock()
        self._started_at = clock() if start_time is None else start_time
        self.version = version
        self.refresh_timeout_ms = refresh_timeout_ms
        self.socket_connected = False
        self.last_session_established = None
        self.last_token_refresh = None
        self.last_token_reload = None
        self.last_refresh_ms = None
        self.max_refresh_ms = None
        self.last_save_ms = None

    def set_socket_connected(self, connected):
        """Record connectivity; stamps the session time on a False->True edge."""
        with self._lock:
            connected = bool(connected)
            was_connected = self.socket_connected
            self.socket_connected = connected
            if connected and not was_connected:
                self.last_session_established = _utc_now_iso()
            return connected != was_connected

    def mark_token_refresh(self, request_ms=None, save_ms=None, total_ms=None):
        """
        Record a successful Fortnox token refresh (production rotation).

        ``request_ms`` is the HTTP round trip, ``save_ms`` the storage write
        and ``total_ms`` the whole attempt. The last two matter most: Fortnox
        has already invalidated the old refresh token while the save runs.
        """
        with self._lock:
            self.last_token_refresh = _utc_now_iso()
            if total_ms is None and (request_ms is not None or save_ms is not None):
                total_ms = (request_ms or 0) + (save_ms or 0)
            self.last_refresh_ms = (
                None if total_ms is None else int(round(total_ms))
            )
            self.last_save_ms = (
                None if save_ms is None else int(round(save_ms))
            )
            if self.last_refresh_ms is not None:
                self.max_refresh_ms = max(
                    self.max_refresh_ms or 0, self.last_refresh_ms
                )

    def mark_token_reload(self):
        """Record a read-only reload of the access token from storage."""
        with self._lock:
            self.last_token_reload = _utc_now_iso()

    def snapshot(self):
        """Return the JSON-safe status payload."""
        with self._lock:
            uptime = max(0, int(self._clock() - self._started_at))
            return {
                "status": "ok" if self.socket_connected else "degraded",
                "version": self.version,
                "socket_connected": self.socket_connected,
                "last_session_established": self.last_session_established,
                "last_token_refresh": self.last_token_refresh,
                "last_token_reload": self.last_token_reload,
                "last_refresh_ms": self.last_refresh_ms,
                "max_refresh_ms": self.max_refresh_ms,
                "last_save_ms": self.last_save_ms,
                "refresh_timeout_ms": self.refresh_timeout_ms,
                "uptime_seconds": uptime,
            }


def status_code(payload):
    """200 while the socket is connected, 503 otherwise."""
    return 200 if payload.get("status") == "ok" else 503


class _HealthHandler(BaseHTTPRequestHandler):
    state = None  # set on the subclass created by create_server
    server_version = "FortnoxBotHealth/1.0"

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        logger.debug("healthz: " + fmt, *args)

    def _send(self, code, body, content_type):
        payload = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):  # noqa: N802 - stdlib signature
        path = self.path.split("?", 1)[0].rstrip("/") or "/"

        if path == "/healthz":
            snapshot = self.state.snapshot()
            self._send(
                status_code(snapshot),
                json.dumps(snapshot),
                "application/json",
            )
            return

        if path == "/":
            snapshot = self.state.snapshot()
            self._send(
                status_code(snapshot),
                f"Fortnox Slack Bot: {snapshot['status']}\n",
                "text/plain; charset=utf-8",
            )
            return

        self._send(404, "Not found\n", "text/plain; charset=utf-8")


def create_server(state, port=DEFAULT_PORT, host="0.0.0.0"):
    """Build (but do not start) the health HTTP server."""
    handler = type("HealthHandler", (_HealthHandler,), {"state": state})
    return ThreadingHTTPServer((host, port), handler)


def start_health_server(state, port=None, host="0.0.0.0"):
    """
    Start the health endpoint in a daemon thread.

    Returns the server, or None when no port is configured or binding fails.
    A failure here must never stop the bot from running.
    """
    if port is None:
        raw_port = os.environ.get("PORT", str(DEFAULT_PORT))
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            logger.warning(f"Invalid PORT={raw_port!r} - health endpoint disabled")
            return None

    if not port:
        logger.info("PORT not set - health endpoint disabled")
        return None

    try:
        server = create_server(state, port=port, host=host)
    except OSError as e:
        logger.warning(f"Could not bind health endpoint on port {port}: {e}")
        return None

    thread = threading.Thread(
        target=server.serve_forever,
        name="healthz-server",
        daemon=True,
    )
    thread.start()
    logger.info(f"🩺 Health endpoint listening on http://{host}:{port}/healthz")
    return server
