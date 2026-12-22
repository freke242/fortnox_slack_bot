# 005 — Exponential backoff with jitter for reconnects

**Status:** Done
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/bot.py`
**Depends on:** [001](001-socket-mode-watchdog.md)

## Problem

`start_bot_with_reconnection()` retries a quick failure after a fixed 5s
sleep. During the 2026-12-21 wedge this produced ~56 attempts in 10 minutes
with identical timing, which is noisy and risks tripping Slack limits. In
practice the SDK handles reconnects internally, so this loop mostly governs
handler restarts — but it should still back off.

## Tasks

- [x] Replace the fixed 5s delay with exponential backoff: 5s, 10s, 20s,
      40s, capped at 60s.
- [x] Add ±20% jitter.
- [x] Reset the backoff after a session stays up for ≥5 minutes.
- [x] Log attempt number, delay and reason.
- [x] Keep the "ran for a while → reconnect immediately" fast path.

## Acceptance criteria

- [x] Rapid consecutive failures produce increasing delays with jitter.
- [x] A stable session resets the delay to 5s.
- [x] No delay exceeds 60s.
- [x] Delays are visible in logs.

## Notes

The watchdog from [001](001-socket-mode-watchdog.md) still owns the terminal
case: after 180s without a healthy session the process exits, so the backoff
never runs forever.

## Resolution (2026-12-22)

- New `src/reconnect_backoff.py`: `next_reconnect_delay()` (5s, 10s, 20s,
  40s, capped at 60s, ±20% jitter) and a `ReconnectBackoff` class that resets
  after a session stays up for 300s.
- `start_bot_with_reconnection()` now uses the backoff for both clean
  disconnects and exceptions, logs the retry number and delay, and keeps the
  fast reconnect after a stable session.
- Removed the old `max_reconnects = 100` counter: the watchdog owns the
  terminal case, so there is no second, redundant exit path.
- Unit tests: `tests/unit/test_backoff.py` (growth, cap, jitter bounds,
  reset after stable session, no reset after a short one).
