# 026 — Switch Socket Mode to the `websocket_client` adapter (phase 1)

**Status:** Open
**Priority:** P1
**Type:** Dependency / client swap
**Phase:** 1
**Depends on:** [021](021-socket-mode-wedge-root-cause.md) (root cause),
[025](025-deploy-safe-shutdown.md) (shutdown path)

## Problem

The builtin Socket Mode client wedges permanently after a broken TLS read
([021](021-socket-mode-wedge-root-cause.md), upstream #2268). The upstream fix
(PR #2269, fresh reader per reconnect) is merged but **not released**; latest
PyPI is 3.53.0 and its `socket_mode/builtin/` is identical to our pinned
3.52.0. Until a release exists, every wedge costs a process restart.

## Proposed change

Use Bolt's first-party alternative adapter instead of patching an unreleased
SDK:

```python
from slack_bolt.adapter.socket_mode.websocket_client import SocketModeHandler
```

with `websocket-client` pinned in `requirements.txt`.

### What was verified (2026-12-29, installed packages)

- `slack_bolt 1.31.2` already ships
  `slack_bolt/adapter/socket_mode/websocket_client/`; the default import is
  `builtin`, so this is a one-line import change.
- Its `SocketModeHandler` accepts the arguments we already pass
  (`app`, `app_token`, `trace_enabled=False`) and exposes `start()` and
  `client.is_connected()`, so the watchdog probe is unchanged.
- `slack_sdk 3.52.0`'s `socket_mode/websocket_client` starts **one thread per
  session** (`_current_session_thread`, `daemon=True`) and replaces it when a
  session is replaced — structurally the same property PR #2269 gives the
  builtin client. The stale OpenSSL error queue on a long-lived receive thread
  does not apply.
- `slack_sdk` declares `websocket-client>=1.9.2,<2` for Python ≥ 3.10 (the
  container is 3.11). It is **not installed today**, so this adds one wheel.

Not verified (to be proven by the drill/soak): reconnect behaviour over long
outages, and `close()` latency on shutdown.

## Drill acceptance (extend `scripts/drill_watchdog.sh`)

| Case | Assertion |
|---|---|
| Brief cut (existing `MODE=exec`) | watchdog trips, `Re-executing …`, second app start, one entrypoint banner |
| **Sustained cut > 60 s (`MODE=recover`)** | with the default 180 s threshold the watchdog must **not** trip; after traffic is restored the client reconnects on its own, exactly one `Starting to receive messages` follows the restore, no duplicate/orphan session threads |
| **`MODE=sigterm`** | `docker stop -t 45` exits promptly after the shutdown log, no SIGKILL wait; `handler.close()` does not hang the process |
| `MODE=exit` | exit 42 fallback unchanged |

The production exit path does not depend on `close()`: the SIGTERM handler
from [025](025-deploy-safe-shutdown.md) waits for the refresh lock and calls
`os._exit(0)`. The drill tests `close()` separately so we know whether a
future graceful path is safe.

## Rollout

1. Staging: pin the dependency, switch the import, log the active client at
   startup (`Socket Mode client: websocket-client`).
2. Run all four drill cases locally.
3. Staging: deploy, watch one natural wedge or force one via the drill, then
   soak **72 h** with the watchdog quiet.
4. Production: deploy after the soak; rollback is a one-line import revert +
   dependency removal (image from the previous tag).

## Risks

- Third-party adapter: Bolt's docs recommend `builtin` "unless you have
  strong reasons"; the upstream wedge is that reason.
- `websocket-client` has its own reconnect quirks; the watchdog remains the
  backstop, and a re-exec still cures a bad client state.
- The non-daemon `message_workers` executor can delay interpreter shutdown;
  hence the `os._exit(0)` exit path.

## Acceptance criteria

- [ ] `websocket-client` pinned; import switched; startup logs the client.
- [ ] All four drill cases green, including sustained-drop recovery.
- [ ] Staging: 72 h, no wedge, no watchdog trip on a healthy idle connection.
- [ ] Production on the adapter; one real rotation/day observed.
- [ ] [021](021-socket-mode-wedge-root-cause.md) updated: Plan A shipped, Plan B unused.
