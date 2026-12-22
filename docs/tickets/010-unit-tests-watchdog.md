# 010 — Unit tests for watchdog and backoff logic

**Status:** Done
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

- [x] Extract pure helpers, e.g.
      `socket_watchdog_expired(last_healthy, now, threshold)` and
      `next_reconnect_delay(attempt, rng)`, or small classes that take an
      injectable clock.
- [x] Add `tests/unit/test_watchdog.py` and `tests/unit/test_backoff.py`
      using stdlib `unittest` (no pytest in the venv).
- [x] Cover: threshold boundary, reset after healthy, no false positive on
      idle-but-connected, delay growth, cap, jitter range, reset after a
      stable session.
- [x] Ensure `python -m unittest discover -s tests/unit` runs without
      network or credentials.

## Acceptance criteria

- [x] `./venv/bin/python -m unittest discover -s tests/unit -v` passes.
- [x] Tests take <1s and do not import Slack or Fortnox clients.
- [x] The watchdog exit path itself is injected/mocked, so tests never call
      `os._exit`.

## Notes

Keep existing integration scripts untouched; they are run manually.

## Resolution (2026-12-22)

- New `tests/unit/` (stdlib `unittest`, no network, no Slack/Fortnox imports
  in the modules under test):
  - `test_watchdog.py` — threshold boundary, idle-but-connected, recovery
    reset, probe exceptions, single exit with injected `exit_func`.
  - `test_backoff.py` — growth, cap, jitter bounds, stable-session reset.
  - `test_startup_refresh.py` — retry/alerts/dead-token behaviour.
  - `test_health.py` — payload, 200/503, real loopback `/healthz` request.
  - `test_token_reload.py` — TTL, force reload, production no-op.
- `./venv/bin/python -m unittest discover -s tests/unit` → 38 tests, ~0.06s.
- Existing integration scripts in `tests/` untouched.
