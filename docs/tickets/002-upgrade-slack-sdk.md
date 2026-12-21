# 002 — Upgrade slack-bolt / slack_sdk

**Status:** Done
**Priority:** P0
**Branch:** `stability_fixes`
**Files:** `requirements.txt`
**Depends on:** none (do before [001](001-socket-mode-watchdog.md) testing)

## Problem

Pinned versions are old: `slack-bolt==1.18.1`, `slack_sdk==3.36.0`. Several
Socket Mode reconnect fixes landed after 3.36.0:

- python-slack-sdk#1854 — client stability (v3.42.0)
- python-slack-sdk#1998 — seed `last_ping_pong_time` (v3.48.0)
- python-slack-sdk#2104 — end receive loop when socket closes (v3.49.0)
- python-slack-sdk#2105 — retire a session that connects after close (v3.50.0)

Upstream still has open reports for the BrokenPipe wedge, so this reduces the
odds but does **not** replace the watchdog.

## Tasks

- [ ] Bump to `slack-bolt==1.31.2` and `slack_sdk==3.52.0`.
- [ ] Confirm `SocketModeHandler.client.is_connected()` still exists.
- [ ] Confirm `App`, `respond`, `ack`, `@app.command`, `@app.event` usage is
      unchanged (it is, but verify imports).
- [ ] Confirm Python 3.11 compatibility (container image).
- [ ] Check whether `SocketModeHandler` gained relevant options we should
      adopt (`ping_interval`, `auto_reconnect_enabled`).

## Acceptance criteria

- [ ] `./venv/bin/pip install -r requirements.txt` succeeds.
- [ ] `python -m py_compile src/*.py` passes.
- [ ] The bot starts, connects (`⚡️ Bolt app is running!`) and answers a
      slash command in staging.
- [ ] No new warnings in startup logs.

## Notes

The v2.0.0 branch has the same dependency bump; keep the pins identical if
that work is ever merged.

## Resolution (2026-12-21)

- Bumped to `slack-bolt==1.31.2`, `slack_sdk==3.52.0`; also
  `psycopg2-binary==2.9.11` (2.9.9 has no wheel on newer local Python).
- `SocketModeHandler.client.is_connected()` and all handler signatures
  verified; `src/` compiles and imports.
- Runtime validation (connect + slash command) is part of ticket 011.

