# Engineering tickets — current version (v1.x)

Fixes for the **current** bot version, based on the 2026-12-21 outage.
Branch: `stability_fixes` (off `main` @ `f7de5f6`).

**Incident summary:** both services wedge in a Slack Socket Mode reconnect
loop (`BrokenPipeError` on every new session, ~10 s apart). The builtin
`SocketModeClient` keeps a broken OpenSSL error queue on the long-lived
receive thread, so the process stays alive but deaf until it restarts
([python-slack-sdk #2268](https://github.com/slackapi/python-slack-sdk/issues/2268)
/ [bolt-python #1669](https://github.com/slackapi/bolt-python/issues/1669)).
On 2026-12-21 production was silent ~10 minutes until a manual redeploy. The
2026-12-22 → 12-28 follow-up showed this is not a one-off: 12 storms in six
days on staging (4 needed a watchdog restart) and production wedged for
6 d 20 h from 2026-12-22 00:27 until a redeploy on 2026-12-28. This was
**not** a Fortnox token failure. The root fix is
[021](021-socket-mode-wedge-root-cause.md); the watchdog and the `ALWAYS`
restart policy are the interim mitigation.

The full v2.0.0 token-pool work is **not** part of this effort; it lives on
the `token_system` branch (`e360473`).

## Status legend

| Status | Meaning |
|---|---|
| Open | Not started |
| In progress | Being worked on |
| Blocked | Waiting on a decision or external action |
| Done | Merged / verified |

## Remediation phases

| Phase | Scope | Tickets |
|---|---|---|
| 0 | Deploy-safe shutdown: SIGTERM handler, `setpriv` entrypoint, drain 45 s, re-exec hardening | [025](025-deploy-safe-shutdown.md) |
| 1 | Replace the wedging Socket Mode client | [026](026-websocket-client-adapter.md) |
| 2a | Make rotation single-writer before the volume goes | [027](027-single-writer-token-rotation.md) |
| 2b | Remove the `/data` volume and its handover failure mode | [024](024-consider-dropping-data-volume.md) |
| 3 | External heartbeat + redeploy worker | [022](022-external-dead-mans-switch.md) |
| — | Root cause once an SDK release exists | [021](021-socket-mode-wedge-root-cause.md) |

## Tickets

| ID | Ticket | Priority | Status |
|---|---|---|---|
| [001](001-socket-mode-watchdog.md) | Socket-mode watchdog with admin alert | P0 | Done |
| [002](002-upgrade-slack-sdk.md) | Upgrade slack-bolt / slack_sdk | P0 | Done |
| [003](003-remove-force-token-from-env.md) | Remove `FORCE_TOKEN_FROM_ENV` override | P0 | Done |
| [004](004-one-shot-token-bootstrap.md) | One-shot token bootstrap script + runbook | P0 | In progress |
| [005](005-reconnect-backoff.md) | Exponential backoff with jitter for reconnects | P1 | Done |
| [006](006-stop-token-logging.md) | Stop logging token fragments | P1 | Done |
| [007](007-startup-refresh-retries.md) | Bounded retries on startup token-refresh failure | P1 | Done |
| [008](008-gitignore-token-pool.md) | Ignore `fortnox_token_pool.json` in `.gitignore` | P1 | Done |
| [009](009-healthz-endpoint.md) | Add `/healthz` endpoint | P2 | Done |
| [010](010-unit-tests-watchdog.md) | Unit tests for watchdog and backoff logic | P2 | Done |
| [011](011-release-v1-0-1.md) | Release v1.0.1 and verify in production | P0 | Done |
| [012](012-staging-token-reload.md) | Reload access token from storage in read-only mode | P1 | Done |
| [013](013-staging-readonly-db-role.md) | Read-only database role for staging | P2 | Done |
| [014](014-egress-hardening-and-alert-targets.md) | Egress hardening evaluation + alert-target hardening | P2 | Done |
| [015](015-bot-status-command.md) | `/bot status` health command | P2 | Done |
| [016](016-version-number.md) | Version number as a single source of truth | P2 | Done |
| [017](017-refresh-latency-instrumentation.md) | Measure Fortnox token-refresh latency | P1 | Done |
| [018](018-fortnox-request-timeouts.md) | Explicit timeouts on Fortnox API requests | P1 | Done |
| [019](019-crash-safe-rotation-marker.md) | Crash-safe rotation marker (v2-lite) | P2 | Done |
| [020](020-railway-usage-in-status.md) | Railway usage in `/bot status` | P2 | Blocked |
| [021](021-socket-mode-wedge-root-cause.md) | Socket Mode wedge: fix the root cause upstream | P1 | Open |
| [022](022-external-dead-mans-switch.md) | External heartbeat + redeploy worker (phase 3) | P2 | Open |
| [023](023-watchdog-in-process-reexec.md) | Watchdog restarts the process in place (v1.0.2) | P1 | Done |
| [024](024-consider-dropping-data-volume.md) | Consider dropping the `/data` volume | P2 | Open |
| [025](025-deploy-safe-shutdown.md) | Deploy-safe shutdown and re-exec hardening (phase 0) | P1 | Open |
| [026](026-websocket-client-adapter.md) | Switch Socket Mode to the `websocket_client` adapter (phase 1) | P1 | Open |
| [027](027-single-writer-token-rotation.md) | Single-writer token rotation (advisory lock) (phase 2a) | P1 | Open |

## Progress

- Done: 19 / 27
- In progress: 1 (004 live replace)
- Open: 6 (021 upstream SDK fix, 022 external switch, 024 volume,
  025 shutdown, 026 client swap, 027 rotation lock)
- Blocked: 1 (020: project tokens cannot query workspace usage)
- P0 remaining: 1 (004 awaiting a fresh grant)
- P1 remaining: 4 (021, 025, 026, 027)
- P2 remaining: 3 (020 credential model, 022 second net, 024 volume)

## How to update a ticket

1. Change the ticket's `**Status:**` line to `Open`, `In progress`, `Done`
   or `Blocked`.
2. Update the same ticket's row in the table above.
3. Adjust the progress counters.
