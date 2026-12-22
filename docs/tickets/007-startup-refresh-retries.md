# 007 — Bounded retries on startup token-refresh failure

**Status:** Done
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/bot.py`
**Depends on:** [003](003-remove-force-token-from-env.md)

## Problem

If the startup Fortnox refresh fails, the bot logs instructions and then
`time.sleep(3600); exit(1)`. For an hour the container is alive but does not
start Slack, send an alert or answer anything. Railway sees a healthy
container, so nothing restarts. A transient Fortnox 5xx or timeout therefore
takes the bot down silently.

## Tasks

- [x] Send one admin alert on the first failure (if configured).
- [x] Retry the refresh with backoff: 30s, 60s, 120s (3 attempts).
- [x] On success, continue normal startup.
- [x] On final failure, log CRITICAL and `exit(1)` so Railway restarts the
      container (do not sleep for an hour).
- [x] Distinguish permanent 4xx (`invalid_grant`, no retry) from transient
      failures (`Timeout`, 5xx, network) using the existing `_TOKEN_DEAD`
      sentinel.
- [x] Keep the container from hot-looping by relying on Railway's restart
      behavior; verify its restart policy.

## Acceptance criteria

- [x] Bad credentials: one alert, three attempts logged, container exits
      nonzero instead of sleeping.
- [x] Transient failure followed by success starts normally.
- [x] `invalid_grant` does not retry.
- [x] No `sleep(3600)` remains in the startup path.

## Verification

- Local: point `.env` at an invalid refresh token and confirm the exit path.
- Staging: verify the alert and restart behavior.

## Resolution (2026-12-22)

- New `src/startup_refresh.py` with `attempt_startup_refresh()`: initial
  attempt, one admin alert on first failure, then retries after 30s / 60s /
  120s.
- `_TOKEN_DEAD` (4xx/`invalid_grant`) stops immediately: alert once, no
  retries, exit non-zero.
- Final failure logs CRITICAL and `exit(1)`; `time.sleep(3600)` is gone.
- Startup log now points at `scripts/bootstrap_tokens.py --replace`.
- Unit tests: `tests/unit/test_startup_refresh.py` (success, transient
  retry, exhausted, dead on first and on a later attempt).
