# 009 — Add `/healthz` endpoint

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `src/bot.py` (or a small `src/health.py`)
**Depends on:** [001](001-socket-mode-watchdog.md)

## Problem

The bot is Socket Mode only: nothing listens on `PORT`, so Railway and
external monitors cannot tell whether the app is healthy. Today's outage
looked healthy from Railway's perspective (container up, CPU idle) while the
bot was deaf.

## Tasks

- [x] Start a tiny HTTP server on `$PORT` (default 3000) in a daemon thread,
      bound to `0.0.0.0`.
- [x] `GET /healthz` returns JSON:
      `{"status": "ok|degraded", "socket_connected": bool,
      "last_session_established": iso8601|null,
      "last_token_refresh": iso8601|null, "uptime_seconds": int}`.
- [x] HTTP 200 when connected, 503 otherwise.
- [x] Never expose tokens, env values or internals.
- [x] Keep it dependency-free (`http.server.ThreadingHTTPServer`), or reuse
      Flask only if it is already installed.
- [x] Optionally add `GET /` with a one-line status page.

## Acceptance criteria

- [x] `curl localhost:3000/healthz` returns the JSON locally.
- [x] Returns 503 while the socket is down, 200 after reconnect.
- [x] Does not block or slow Slack processing.
- [x] Documented in `docs/RAILWAY_DEPLOYMENT.md`, including how to enable a
      Railway health check against it.

## Notes

Railway currently has no health check configured. A `/healthz` check plus a
restart-on-unhealthy policy is a second safety net behind the in-process
watchdog.

## Resolution (2026-12-22)

- New `src/health.py`: dependency-free `ThreadingHTTPServer` on `$PORT`
  (default 3000, `0.0.0.0`), daemon thread, fails open if the port is
  unavailable.
- `GET /healthz` → JSON `status`/`socket_connected`/
  `last_session_established`/`last_token_refresh`/`last_token_reload`/
  `uptime_seconds`, HTTP 200 when connected and 503 otherwise.
  `GET /` returns a one-line text status; anything else is 404.
- `src/bot.py` starts it at boot and feeds connectivity from a 5s monitor
  thread; token refreshes/reloads stamp the timestamps.
- No tokens, env values or internals are exposed.
- Docs: `docs/RAILWAY_DEPLOYMENT.md` → Monitoring → Health endpoint,
  including the Railway healthcheck path.
- Unit tests: `tests/unit/test_health.py` (payload, status codes,
  transitions, real loopback request).
