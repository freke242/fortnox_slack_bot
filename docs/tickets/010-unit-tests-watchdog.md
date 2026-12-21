# 010 — Unit tests for watchdog and backoff logic

**Status:** Open
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `tests/unit/` (new), `src/bot.py` (refactor helpers)
**Depends on:** [001](001-socket-mode-watchdog.md),
[005](005-reconnect-backoff.md)

## Problem

The watchdog and backoff are the safety net for a production outage, but
there is no automated test for them. The existing `tests/` are integration
scripts that need Fortnox credentials.

## Tasks

- [ ] Extract pure helpers, e.g.
      `socket_watchdog_expired(last_healthy, now, threshold)` and
      `next_reconnect_delay(attempt, rng)`, or small classes that take an
      injectable clock.
- [ ] Add `tests/unit/test_watchdog.py` and `tests/unit/test_backoff.py`
      using stdlib `unittest` (no pytest in the venv).
- [ ] Cover: threshold boundary, reset after healthy, no false positive on
      idle-but-connected, delay growth, cap, jitter range, reset after a
      stable session.
- [ ] Ensure `python -m unittest discover -s tests/unit` runs without
      network or credentials.

## Acceptance criteria

- [ ] `./venv/bin/python -m unittest discover -s tests/unit -v` passes.
- [ ] Tests take <1s and do not import Slack or Fortnox clients.
- [ ] The watchdog exit path itself is injected/mocked, so tests never call
      `os._exit`.

## Notes

Keep existing integration scripts untouched; they are run manually.
