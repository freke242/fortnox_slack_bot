# 005 — Exponential backoff with jitter for reconnects

**Status:** Open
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

- [ ] Replace the fixed 5s delay with exponential backoff: 5s, 10s, 20s,
      40s, capped at 60s.
- [ ] Add ±20% jitter.
- [ ] Reset the backoff after a session stays up for ≥5 minutes.
- [ ] Log attempt number, delay and reason.
- [ ] Keep the "ran for a while → reconnect immediately" fast path.

## Acceptance criteria

- [ ] Rapid consecutive failures produce increasing delays with jitter.
- [ ] A stable session resets the delay to 5s.
- [ ] No delay exceeds 60s.
- [ ] Delays are visible in logs.

## Notes

The watchdog from [001](001-socket-mode-watchdog.md) still owns the terminal
case: after 180s without a healthy session the process exits, so the backoff
never runs forever.
