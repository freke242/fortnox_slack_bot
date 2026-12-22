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

- [ ] Add the v1.0.1 section to `docs/CHANGELOG.md`.
- [ ] Confirm `railway.json` / Dockerfile still build (Python 3.11 image).
- [ ] Deploy `stability_fixes` to **staging** first (temporary
      `railway up --service staging` or point the service at the branch).
- [ ] Soak on staging for 24–48h; confirm no reconnect loops and that the
      watchdog stays quiet on a healthy idle connection.
- [ ] Exercise the watchdog once on staging (block egress) and confirm
      auto-restart plus the admin alert.
- [ ] Merge `stability_fixes` → `main` and push.
- [ ] `railway deployment redeploy --service production --yes`.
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
- Outstanding before the release:
  - 24–48h soak on staging.
  - Watchdog drill (block egress / stop the session) — needs SSH access
    (`railway ssh keys add`) or a temporary start command.
  - Confirm `/healthz` from inside the container, then optionally set the
    Railway healthcheck path.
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
