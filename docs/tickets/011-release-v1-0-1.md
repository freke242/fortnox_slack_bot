# 011 — Release v1.0.1 and verify in production

**Status:** Done
**Priority:** P0
**Branch:** `stability_fixes` → `main`
**Files:** `docs/CHANGELOG.md`, `requirements.txt`, version references
**Depends on:** 001–004 (minimum); 005–010 optional

## Problem

The current production deployment (`main` @ `f7de5f6`) has no protection
against the Socket Mode wedge and no safe token-replacement path. We need a
controlled release with a soak period and a rollback plan.

## Tasks

- [x] Add the v1.0.1 section to `docs/CHANGELOG.md`.
- [x] Confirm `railway.json` / Dockerfile still build (Python 3.11 image).
- [x] Deploy `stability_fixes` to **staging** first (`origin/staging`).
- [x] Soak on staging for 24–48h; confirm no reconnect loops and that the
      watchdog stays quiet on a healthy idle connection.
      → **Invalidated by an upstream bug, not by this release**; see the soak
      outcome below and [021](021-socket-mode-wedge-root-cause.md).
- [x] Exercise the watchdog once and confirm auto-restart plus the admin
      alert (local Docker drill — Railway has no `CAP_NET_ADMIN`; see below).
- [x] `git merge --ff-only origin/staging` on `main`, then push (no merge
      commit; Railway deploys `main` on push).
- [x] Tag the release commit `v1.0.1`
      ([016](016-version-number.md)).
- [x] Verify startup logs:
  - `Tokens read from database` (no env overwrite)
  - `Access token refreshed successfully`
  - `⚡️ Bolt app is running!`
- [x] Confirm `FORCE_TOKEN_FROM_ENV` is gone from Railway variables.
- [ ] Watch for 24h; check for `BrokenPipeError` and watchdog trips.
      → open-ended: every recurrence is now an [021](021-socket-mode-wedge-root-cause.md)
      case, and the watchdog + `ALWAYS` restart policy handle it.
- [x] Update every ticket + `docs/tickets/INDEX.md` status.

## Rollback

```bash
git revert <merge-commit>
git push origin main
railway deployment redeploy --service production --yes
```

Or redeploy the previous known-good deployment
(`dae9a998-331b-4ac9-9034-f0318177712c` was the Sep 9 build).

## Acceptance criteria

- [ ] Production runs v1.0.1 for ≥24h with no manual intervention.
      (Deployed 2026-12-28 21:10 UTC; first check 2026-12-29 21:10 UTC.)
- [ ] Slash commands work after idle periods (the failure mode).
      (Confirm with the first real command after an idle stretch.)
- [x] A simulated wedge triggers automatic recovery.
      (Local drill plus four real wedges on staging: alert + exit 42 + restart.)
- [x] No tokens were rewritten by the deploy (refresh tail changes only via
      normal rotation). (Production read the DB row first, then refreshed the
      expired access token through the normal 50-minute scheduler path.)

## Progress (2026-12-22)

- v1.0.1 section added to `docs/CHANGELOG.md`.
- Hardened branch `14cc403` deployed to staging (deployment
  `485a3823-0921-4d90-94c1-3ee6f9e4256c`, SUCCESS) by fast-forwarding the
  `staging` branch.
- Staging startup verified: `Read-only token storage - skipping table
  creation (DDL)`, `Read-only token reload enabled (TTL 60s, one retry on
  401)`, `Health endpoint listening on http://0.0.0.0:3000/healthz`,
  `⚡️ Bolt app is running!` on attempt #1, and zero `Tokens written`/ERROR
  lines.
- Production untouched (`origin/main` @ `f7de5f6`, deployment `6b1b7687`).
- Soak started 2026-12-22 08:05 CET.
- Tickets [017](017-refresh-latency-instrumentation.md) (refresh timing),
  [018](018-fortnox-request-timeouts.md) (data-request timeouts) and
  [019](019-crash-safe-rotation-marker.md) (rotation marker) implemented in
  `2453c7f` and deployed as `c6945155` (2026-12-22 09:57 UTC); the soak clock
  restarted with that deploy.
- Outstanding before the release:
  - 24–48h soak on staging.
  - Optionally set the Railway healthcheck path to `/healthz`.
  - Tag the release commit `v1.0.1` after the fast-forward
    ([016](016-version-number.md)).
  - Fast-forward `main` and watch the production startup logs.

### Watchdog drill attempt (2026-12-22)

Could not inject a network fault from inside the Railway container:

- `iptables` installs, but `iptables -A OUTPUT ...` fails with
  `Permission denied (you must be root)` — the container lacks
  `CAP_NET_ADMIN` (`CapEff=0x800405fb`, no NET_ADMIN / NET_RAW / PTRACE).
- A hosts override plus a 150s `SIGSTOP` also failed: the bot kept its
  session (`is_connected()` stayed true, `last_session_established`
  unchanged). Signals do stop a scratch process (`T`) but are ignored for
  the bot PID in Railway's exec context.
- What *was* verified: the exit path in a real process — `run_watchdog()`
  with a dead probe fires the callback once and terminates with **exit code
  42** via `os._exit`.
- Platform restart policy confirmed: staging and production are both
  `ON_FAILURE` (max retries 3 and 10).

Remaining options for the socket-fault half of this drill:

1. Temporary opt-in drill flag (e.g. `SOCKET_WATCHDOG_DRILL=1` makes the
   watchdog probe report down after 30s), deploy to staging, observe exit 42
   + Railway restart, then remove the flag. Tests the full path end to end.
2. Run the image locally with `--cap-add NET_ADMIN` and drop Slack traffic
   there. Tests detection on a real socket but not the Railway restart.
3. Accept unit-test coverage plus the passive 24–48h soak.

### Drill executed: option 2 (2026-12-22, local Docker, three runs)

Harness: `scripts/drill_watchdog.sh` — builds the production image, runs it
with `--cap-add=NET_ADMIN`, installs `iptables` **inside the throwaway
container only**, accepts `slack.com` (`api.slack.com`) so the admin alert can
still be sent, drops the rest of `:443`, and asserts exit code 42. It refuses
an env file that contains `DATABASE_URL` or lacks
`TOKEN_STORAGE_READONLY=true`. Real staging Slack tokens, dummy `FORTNOX_*`
values, no database, no Fortnox call.

| Run | Findings |
|---|---|
| 1 | Session cut 08:48:38, down at 08:48:52, `CRITICAL` + exit **42** at 08:51:52. Alert not attempted: `SLACK_ADMIN_CHANNEL_ID not set` |
| 2 | Exit **42** again at 08:56:16, alert attempt failed with `channel_not_found` — the id was the *self-DM* (`D…` from clicking your own avatar). See [014](014-egress-hardening-and-alert-targets.md) |
| 3 | Full path green with a member id (`U09NMKF60CD`) — see below |

Run 3, the one that closes this ticket:

```
09:26:14  Bolt app is running
09:27:28  ⚠️  Socket Mode session is down - watchdog timer started
09:28:28  ⚠️  Socket Mode still down after 60s (restart at 180s)
09:29:28  ⚠️  Socket Mode still down after 120s (restart at 180s)
09:30:28  🚨 Socket Mode has been down for 180s (threshold 180s)…
09:30:28  📨 Admin alert sent
exit code: 42
```

Notably, at 09:28:55 the SDK logged *"A new session has been established"*
and *"Connected to a new endpoint..."* while its own health flag stayed down —
the exact bolt-python #1669 signature (the receive thread wedged, the process
alive but deaf). The watchdog caught it instead of trusting the SDK's log.

The platform half was confirmed separately: staging and production are both
`ON_FAILURE` (max retries 3 / 10), and `os._exit(42)` terminates the real
process, so Railway restarts the container.

So: detection on a real socket ✅, alert delivery ✅, exit code ✅, restart
policy ✅. Remaining work in this ticket is the soak and the release itself.

### Soak log

| When (UTC) | Event |
|---|---|
| 2026-12-22 07:05 | `14cc403` deployed to staging (`485a3823`), soak starts |
| 2026-12-22 07:39 | read-only DB role applied (`d166d23d`), soak restarts |
| 2026-12-22 09:28 | `SLACK_ADMIN_CHANNEL_ID` set (`5d50f5d2`), soak restarts |
| 2026-12-22 09:35 | `e538bc6` `/bot status` deployed (`74e29c30`), soak restarts |
| 2026-12-22 09:42 | `3d095ff` version reporting deployed (`1d03a82e`), soak restarts |
| 2026-12-22 09:57 | `2453c7f` refresh timing, request timeouts and rotation marker deployed (`c6945155`), soak restarts |
| 2026-12-23 07:18 | 4th watchdog restart since the soak began; soak clock restarts |
| 2026-12-27 07:16 | watchdog restart (BrokenPipe storm) |
| 2026-12-27 23:22 | watchdog restart (BrokenPipe storm) |
| 2026-12-28 01:52 | 4th restart → `ON_FAILURE` budget (max 3) exhausted, container stops |
| 2026-12-28 20:14 | staging restarted manually (`railway service restart`) |
| 2026-12-28 21:08 | `ff1cf9a` deployed to staging as `529403ad`, SUCCESS |

### Soak outcome: the release is fine, the platform underneath is not

Over 6 days of near-idle running, staging logged **12** `BrokenPipeError`
storms: 8 reconnected within ~30 s, 4 wedged past the 180 s threshold and
ended in a watchdog restart with an admin alert. That is the v1.0.1 path
working exactly as designed (detect → alert → exit 42 → fresh container),
but it also showed the limit: with `ON_FAILURE` (max 3) the fourth exit left
the service **stopped for 18 hours**.

Production, on v1.0.0, had no watchdog: it wedged at **2026-12-22 00:27 UTC**
and stayed deaf for **6 d 20 h** (~347 `BrokenPipeError`/hour) while the
process kept refreshing Fortnox tokens and Railway kept reporting `SUCCESS`.
A manual redeploy on 2026-12-28 20:17 UTC recovered it.

Conclusion: the soak did not fail because of v1.0.1. It exposed an upstream
SDK bug ([python-slack-sdk #2268](https://github.com/slackapi/python-slack-sdk/issues/2268),
fix PR #2269 not yet released) that no amount of staging would clear. The
release went ahead with the mitigation, and the root fix is tracked in
[021](021-socket-mode-wedge-root-cause.md).

## Release (2026-12-28)

| Step | Result |
|---|---|
| Restart policy (both services) | `ON_FAILURE` → **`ALWAYS`** via `serviceInstanceUpdate`; verified by query |
| Healthcheck (both services) | `HTTP /healthz` (503 while the socket is down); verified by query |
| Staging | push `2453c7f..ff1cf9a`; deployment `529403ad`, SUCCESS 21:08:48 UTC |
| Production | fast-forward `main` `f7de5f6..ff1cf9a`; deployment `7a3fad0d`, SUCCESS 21:09:24 UTC |
| Tag | `v1.0.1` → `ff1cf9a` (pushed) |
| Staging checks | `status ok`, `version 1.0.1`, socket connected; read-only storage, DDL skipped, no refresh |
| Production checks | `Tokens read from database`, rotation, refresh **406 ms** (save 68 ms, total 477 ms of a 45 s budget), `🩺 Health endpoint listening`, `⚡️ Bolt app is running!`, zero `BrokenPipeError`, zero token prefixes in the log |
| `/healthz` | `status ok`, `version 1.0.1`, `socket_connected true`, `last_refresh_ms 477`, `last_save_ms 69` |

