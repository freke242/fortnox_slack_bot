# 025 — Deploy-safe shutdown and re-exec hardening (phase 0)

**Status:** Done
**Priority:** P1
**Type:** Reliability
**Phase:** 0 (before the volume is removed)
**Released:** v1.0.3
**Related:** [023](023-watchdog-in-process-reexec.md) (re-exec),
[026](026-websocket-client-adapter.md) (client swap),
[027](027-single-writer-token-rotation.md) (advisory lock)

## Problem

Two gaps make a deploy able to lose a Fortnox rotation, and leave the re-exec
path with sharp edges:

1. **Railway's drain window is 0 s.** `RAILWAY_DEPLOYMENT_DRAINING_SECONDS`
   defaults to **0**: the old container gets `SIGTERM` and is then `SIGKILL`ed
   immediately. A refresh in flight at that moment can be killed after Fortnox
   rotated the refresh token but before we persisted it — the lost-rotation
   failure that [019](019-crash-safe-rotation-marker.md) can only report.
2. **The bot never receives `SIGTERM` anyway.** `deployment/entrypoint.sh`
   drops privileges with `exec su -s /bin/sh botuser -c "…"`, so PID 1 is
   `su` and Python is a child. Docker signals PID 1; `su` does not forward the
   signal, so a Python handler would never run.
3. **Re-exec hardening** (from the second opinion): `execvp` performs a `PATH`
   lookup just before replacing the image; a silent re-exec loop is invisible
   to Railway; the health server socket is not closed explicitly.

## Change

### Shutdown path

- Entrypoint drops privileges with `setpriv` instead of `su`:

  ```sh
  exec setpriv --reuid=botuser --regid=botuser --init-groups python -m src.bot
  ```

  `setpriv` execs, so **Python becomes PID 1** and receives `SIGTERM`
  directly. Verified in the production container: uid 1000, `/app` readable,
  `/data` writable.
- New `src/shutdown.py` (`ShutdownState`): a flag plus a signal handler that
  - logs, sets `shutting_down`,
  - refuses to start new refreshes,
  - waits up to **40 s** for `_refresh_lock` (i.e. the in-flight rotation),
  - then exits with `os._exit(0)` (deterministic; no atexit/executor join).
- `token_refresh_scheduler` and `refresh_fortnox_token` honour the flag.
- Railway `drainingSeconds = 45` on both services via `serviceInstanceUpdate`,
  so `SIGTERM` has time to be handled before the platform's `SIGKILL`.

### Re-exec hardening

- Use `os.execv(sys.executable, …)`: if the original argv[0] has no slash
  (`python`, as in the container), replace it with `sys.executable` so no
  `PATH` lookup happens before the image is replaced.
- Re-exec budget: `WATCHDOG_EXEC_COUNT` / `WATCHDOG_LAST_EXEC_EPOCH` in the
  environment. More than 3 execs within 30 minutes → log CRITICAL and
  `os._exit(42)` instead, so a silent loop becomes a visible crash.
- Close the health server (`shutdown()` + `server_close()`) before exec.

## Verification

- Unit: `ShutdownState` flag, `wait_for_idle` with the refresh idle/running
  and the timeout bound by an injected clock; signal handler exits 0 after
  waiting and 130 on a second signal; re-exec budget maths. 117 unit tests
  green.
- Drill `MODE=sigterm`: `docker stop -t 45` exits promptly, log shows the
  shutdown lines, no SIGKILL.
- Drill `MODE=exec` / `MODE=exit`: unchanged behaviour.
- Staging: deployed v1.0.3, `railway ssh ... kill -TERM 1` → logs
  `SIGTERM received - shutting down` + `No token refresh in flight - exiting
  cleanly`, exit 0, and Railway restarted the deployment 3 s later
  (`ALWAYS`). Production verified healthy on v1.0.3 with PID 1 = `python`.

## Implementation notes (2026-12-29)

- `src/shutdown.py` waits on `_refresh_lock.locked()` rather than trying to
  acquire the lock. A SIGTERM during the **startup** refresh is handled by
  the thread that holds the lock; acquiring it there would deadlock for the
  whole 40 s and then kill the rotation.
- `refresh_fortnox_token()` refuses to start when shutdown has begun, and the
  scheduler's 50-minute / 2-minute sleeps use `ShutdownState.wait()` so they
  wake immediately.
- The watchdog calls `shutdown_state.begin()` before re-executing, drains the
  same way, closes the health server, then `execv`s. `WATCHDOG_EXEC_COUNT`
  and `WATCHDOG_LAST_EXEC_EPOCH` survive the exec; the fourth exec inside
  30 minutes exits 42.
- Container check: the built image runs the entrypoint's `setpriv` line with
  Python as PID 1 and exits 0 on SIGTERM (`/proc/1/comm` = `python`).

## Acceptance criteria

- [x] Entrypoint runs Python as PID 1 (`setpriv`), verified in the image.
- [x] `SIGTERM` produces the shutdown log and exits 0 within the drain window.
- [x] No refresh starts after shutdown begins; an in-flight one completes.
- [x] Re-exec uses `execv` and honours the budget (exec 3× quickly → exit 42).
- [x] `drainingSeconds = 45` on staging and production.
- [x] Unit tests green; `MODE=sigterm` container check green.
