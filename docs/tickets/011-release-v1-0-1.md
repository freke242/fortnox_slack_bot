# 011 — Release v1.0.1 and verify in production

**Status:** In progress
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
- [ ] Soak on staging for 24–48h; confirm no reconnect loops and that the
      watchdog stays quiet on a healthy idle connection.
- [x] Exercise the watchdog once and confirm auto-restart plus the admin
      alert (local Docker drill — Railway has no `CAP_NET_ADMIN`; see below).
- [ ] `git merge --ff-only origin/staging` on `main`, then push (no merge
      commit; Railway deploys `main` on push).
- [ ] Tag the release commit `v1.0.1`
      ([016](016-version-number.md)).
- [ ] Verify startup logs:
  - `Tokens read from database` (no env overwrite)
  - `Access token refreshed successfully`
  - `⚡️ Bolt app is running!`
- [ ] Confirm `FORCE_TOKEN_FROM_ENV` is gone from Railway variables.
- [ ] Watch for 24h; check for `BrokenPipeError` and watchdog trips.
- [ ] Update every ticket + `docs/tickets/INDEX.md` status.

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
- [ ] Slash commands work after idle periods (the failure mode).
- [ ] A simulated wedge triggers automatic recovery.
- [ ] No tokens were rewritten by the deploy (refresh tail changes only via
      normal rotation).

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
| 2026-12-23 09:57 | earliest 24h all-clear → fast-forward `main` (freeze pushes) |

