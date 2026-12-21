# 009 — Add `/healthz` endpoint

**Status:** Open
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

- [ ] Start a tiny HTTP server on `$PORT` (default 3000) in a daemon thread,
      bound to `0.0.0.0`.
- [ ] `GET /healthz` returns JSON:
      `{"status": "ok|degraded", "socket_connected": bool,
      "last_session_established": iso8601|null,
      "last_token_refresh": iso8601|null, "uptime_seconds": int}`.
- [ ] HTTP 200 when connected, 503 otherwise.
- [ ] Never expose tokens, env values or internals.
- [ ] Keep it dependency-free (`http.server.ThreadingHTTPServer`), or reuse
      Flask only if it is already installed.
- [ ] Optionally add `GET /` with a one-line status page.

## Acceptance criteria

- [ ] `curl localhost:3000/healthz` returns the JSON locally.
- [ ] Returns 503 while the socket is down, 200 after reconnect.
- [ ] Does not block or slow Slack processing.
- [ ] Documented in `docs/RAILWAY_DEPLOYMENT.md`, including how to enable a
      Railway health check against it.

## Notes

Railway currently has no health check configured. A `/healthz` check plus a
restart-on-unhealthy policy is a second safety net behind the in-process
watchdog.
