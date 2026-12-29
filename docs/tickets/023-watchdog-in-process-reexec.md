# 023 — Watchdog restarts the process in place (v1.0.2)

**Status:** Done
**Priority:** P1
**Type:** Reliability
**Depends on:** [001](001-socket-mode-watchdog.md) (watchdog),
[021](021-socket-mode-wedge-root-cause.md) (wedge)

## Problem

v1.0.1's watchdog exits 42 after 180 s without a session so Railway starts a
fresh container. That is the only proven cure for the stale-OpenSSL wedge
([021](021-socket-mode-wedge-root-cause.md)), but it makes recovery depend on
the platform:

- 2026-12-28 01:52: staging's fourth exit exhausted `ON_FAILURE`
  (max 3) and the service stayed stopped for 18 h.
- 2026-12-29 02:29: production's restart **hung while re-attaching the
  `/data` volume** (`Mounting volume on: …` was the last line, no entrypoint
  banner), and Railway marked the deployment `CRASHED` with
  `deploymentStopped: true` 35 s later — despite `restartPolicyType: ALWAYS`.
  Outage 3 h 24 min.

The wedge needs a fresh **process**, not a fresh **container**.

## Change

Replace `os._exit(42)` as the primary watchdog action with an in-process
re-exec:

```python
os.execvp(*argv_from_proc_cmdline)
```

- New interpreter, new threads, new OpenSSL state → the wedge is cured the
  same way a container restart cures it.
- No container stop, no volume re-attach, no Railway restart budget, no
  `CRASHED` deployment.
- The volume stays mounted and the working directory is unchanged.

Guards:

- **Refresh safety**: acquire `_refresh_lock` (non-blocking, retry for up to
  30 s) before re-exec so a Fortnox token rotation is never killed mid-flight
  (the rotation marker would otherwise report a lost rotation).
- **Fallback**: if `execvp` raises, log it and `os._exit(42)` — the old
  behaviour, still better than staying deaf.
- **Drill compatibility**: `WATCHDOG_RESTART_MODE=exit` restores exit 42, so
  `scripts/drill_watchdog.sh` keeps asserting the fallback.
- **Faster drill**: `SOCKET_WATCHDOG_THRESHOLD_SECONDS` (default 180) lets the
  local NET_ADMIN drill trip in ~40 s.

Files: `src/process_restart.py` (new, no Slack imports), `src/bot.py`
(wiring), `src/socket_watchdog.py` (env threshold, message wording),
`tests/unit/test_process_restart.py` (new), `tests/unit/test_watchdog.py`.

## Verification

- Unit: argv from `/proc/self/cmdline`, fallback when unreadable, exec called
  with the right executable/argv, mode parsing (`exec` default, `exit`).
- Drill, exec mode (local Docker, `--cap-add=NET_ADMIN`, threshold 30 s):
  socket cut → `Re-executing python -m src.bot for a fresh Socket Mode
  client` → second `Starting Fortnox Slack Bot...` → container still running
  (`running=true entrypoint_banners=1 app_starts=2 re-execs=1`). Passed
  2026-12-29 06:06 UTC.
- Drill, exit mode: exit **42** unchanged (same run, 06:08 UTC).
- Exec semantics without Docker: a probe process that starts the health
  server, calls `restart_process()` and rebinds the same port keeps the
  **same PID** (`phase=1 pid=2193019` → `phase=2 pid=2193019`) and serves
  `/healthz` 200 after the exec — no fork, no port conflict.
- Staging: deploy, then confirm a real wedge (`BrokenPipe` storm) recovers
  without a container restart.
- Production: watch the first wedge; `uptime_seconds` resets, no
  `Mounting volume` line, no deployment status change.

## Follow-ups (split out 2026-12-29)

- [025](025-deploy-safe-shutdown.md): `execv` instead of `execvp`, a re-exec
  budget that falls back to exit 42, and closing the health server before
  exec.
- [026](026-websocket-client-adapter.md): remove the need for restarts by
  switching to the `websocket_client` adapter.

## Release (2026-12-29)

| Step | Result |
|---|---|
| Staging | `b21eafe` → deployment `da323756`, SUCCESS; `/healthz` 200, version **1.0.2**, socket connected |
| Production | `main` fast-forward `ff1cf9a..b21eafe` → deployment `a777659b`, SUCCESS |
| Production startup | `Tokens read from database`, refresh **458 ms** (save 34 ms, total 493 ms), `🩺 Health endpoint listening`, `⚡️ Bolt app is running!`, zero `BrokenPipeError` |
| Tag | `v1.0.2` → `b21eafe` (pushed) |
| Drill | exec mode and exit mode both green (see above) |

Worth recording: this deploy's volume attach took **~57 s** (`Mounting volume`
at 06:09:5x, tokens read 06:10:47) and still succeeded, while the failed
restart on 02:30 was killed after 35 s. The attach is slow and the window is
tight — another reason not to depend on container restarts for the wedge.

## Acceptance criteria

- [x] `src/process_restart.py` + wiring + unit tests.
- [x] Exec-mode drill passes; exit mode still returns 42.
- [ ] Staging survives a real wedge without a container restart.
      (Waiting for the next natural `BrokenPipe` storm; staging is v1.0.2.)
- [ ] Production on v1.0.2; first wedge recovered in place.
      (Deployed; first real wedge still to be observed.)
- [x] CHANGELOG, `docs/AGENTS.md`, ticket 021 updated.
