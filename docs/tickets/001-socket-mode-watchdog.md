# 001 — Socket-mode watchdog with admin alert

**Status:** Open
**Priority:** P0
**Branch:** `stability_fixes`
**Files:** `src/bot.py`
**Depends on:** none

## Problem

`SocketModeHandler.start()` blocks while the SDK reconnects internally. When
the builtin client hits the BrokenPipe state (bolt-python #1669), every
reconnect fails within milliseconds and `start()` never returns. The outer
`start_bot_with_reconnection()` loop — including its max-reconnect exit — is
never reached, so the process stays alive but deaf to Slack until manually
restarted. On 2026-12-21 this lasted until a manual redeploy.

The watchdog removed in `b9462d2` only called `handler.close()`; it did not
guarantee a new container, which is why it "killed the bot".

## Tasks

- [ ] Start a daemon thread when the handler starts; poll
      `handler.client.is_connected()` every 15s.
- [ ] Track `last_healthy` (monotonic). Update it whenever connected; do
      **not** use event timestamps (idle is normal).
- [ ] If continuously disconnected for **180s**, log CRITICAL with the
      session id and elapsed time.
- [ ] Best-effort admin alert via `chat_postMessage` to
      `SLACK_ADMIN_CHANNEL_ID` (5s timeout, exception-safe, sent once).
- [ ] Call `os._exit(42)` — `sys.exit()` from a thread does not stop the
      process, and daemon threads cannot be joined.
- [ ] Stop the watchdog cleanly when `handler.start()` returns normally.
- [ ] Make the threshold a module constant for easy tuning.

## Acceptance criteria

- [ ] A fake handler whose `is_connected()` returns `False` causes process
      exit within threshold + one poll interval.
- [ ] A healthy session that is idle for >1h never trips.
- [ ] Only one alert is sent per incident.
- [ ] Logs state the reason, the outage duration and the exit code.

## Verification

- Unit-level: fake handler test (see [010](010-unit-tests-watchdog.md)).
- Staging: kill the socket (block egress or stop the network namespace) and
  confirm the container restarts automatically and Slack reconnects.
