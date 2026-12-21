# 007 — Bounded retries on startup token-refresh failure

**Status:** Open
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

- [ ] Send one admin alert on the first failure (if configured).
- [ ] Retry the refresh with backoff: 30s, 60s, 120s (3 attempts).
- [ ] On success, continue normal startup.
- [ ] On final failure, log CRITICAL and `exit(1)` so Railway restarts the
      container (do not sleep for an hour).
- [ ] Distinguish permanent 4xx (`invalid_grant`, no retry) from transient
      failures (`Timeout`, 5xx, network) using the existing `_TOKEN_DEAD`
      sentinel.
- [ ] Keep the container from hot-looping by relying on Railway's restart
      behavior; verify its restart policy.

## Acceptance criteria

- [ ] Bad credentials: one alert, three attempts logged, container exits
      nonzero instead of sleeping.
- [ ] Transient failure followed by success starts normally.
- [ ] `invalid_grant` does not retry.
- [ ] No `sleep(3600)` remains in the startup path.

## Verification

- Local: point `.env` at an invalid refresh token and confirm the exit path.
- Staging: verify the alert and restart behavior.
