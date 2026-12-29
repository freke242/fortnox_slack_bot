# 022 — External dead-man's switch: heartbeat + redeploy worker (phase 3)

**Status:** Open
**Priority:** P2
**Type:** Operations / observability
**Phase:** 3
**Related:** [021](021-socket-mode-wedge-root-cause.md) (wedge),
[026](026-websocket-client-adapter.md) (client swap),
[024](024-consider-dropping-data-volume.md) (volume)

## Problem

Everything inside the container can only report while the container runs:

| Date | Failure | Detection |
|---|---|---|
| 2026-12-22 → 12-28 | production deaf (Socket Mode wedge), process alive | none for 6 d 20 h |
| 2026-12-29 | watchdog exited correctly; Railway stopped the deployment when the replacement hung on the volume attach | one admin alert at 02:29, then nothing for 3 h 24 min |

The admin alert arrived **before** the restart failed, so it did not describe
the outage. No external component watches the service, and there is no public
domain, so `/healthz` cannot be probed from outside.

## Design

Two independent pieces: a **heartbeat out** (proves end-to-end liveness) and a
**redeploy worker** (repairs a stopped deployment).

### 1. Outbound heartbeat (bot side)

- New service variable `HEARTBEAT_URL` (e.g. a Healthchecks.io or Better Stack
  ping URL). Unset → feature off.
- A small thread pings it every **2–5 minutes**, and **only while the bot can
  prove it is still receiving from Slack**. A wedged-but-alive container
  therefore stops pinging within one interval.
- **Do not gate on `is_connected()` alone.** The 2026-12-29 drill showed that
  a blackhole leaves a half-open socket that still reports
  `is_connected() == True` (no pong timeout), so a deaf bot would keep
  pinging. The gate needs evidence of traffic: e.g. the last successfully
  received Socket Mode frame/pong timestamp (`WebSocketApp.last_pong_tm` on
  the `websocket_client` adapter) or a periodic bot-triggered round trip.
  Record the chosen probe here when implemented.
- The ping URL is a credential: store it in Railway variables, never in git.
  Log only host + path hash at startup.
- Failure to ping must never affect the bot (log at debug, one warning per
  outage).

This covers: wedge, dead process, stopped container, Railway control-plane
outage that takes the service down. It does **not** cover "process healthy but
not answering Slack" beyond what the socket probe sees — acceptable.

### 2. External redeploy worker

A scheduled function outside Railway that calls the Railway GraphQL/CLI API:

- **Cloudflare Worker cron** (free tier, sub-minute accuracy) or equivalent.
- Every **10–15 minutes**: query the production service/deployment.
  - `stopped == true` or status `CRASHED`/`FAILED` → `redeploy`.
  - latest deployment in `BUILDING`/`DEPLOYING` for > 15 min with no running
    instance → `redeploy` (a hung volume attach shows as a stuck start, not
    as `CRASHED`).
- Optionally also triggered by a webhook from the heartbeat service the moment
  a ping is missed, which gives faster repair than the cron cadence.
- If the redeploy fails, notify (email/webhook) so the operator knows.

### Why not GitHub Actions `schedule`

Demoted from the earlier draft: `schedule` is best-effort (5–30 min delays,
dropped runs under load), burns CI minutes polling, and is auto-disabled after
60 days without commits in public repositories. Keep it only as a stopgap if
no Cloudflare/other scheduler is available.

Railway's own cron service is also a poor fit: it lives on the same control
plane whose failure we want to detect.

## Credential

- A Railway **project token** for the production environment, stored in the
  external worker (Cloudflare secret), **never** in the bot's environment.
- Scope: it can deploy the bot project. Rotate it with the worker's config.
- Pin the Railway API version/CLI in the worker; never pipe CLI output into
  `head`/`grep -q` (SIGABRT, see `docs/AGENTS.md`).

## Acceptance criteria

- [ ] `HEARTBEAT_URL` implemented; pings stop when the socket is unhealthy
      (verified by cutting traffic in the drill).
- [ ] Heartbeat service alerts on a missed window (test by pausing the bot).
- [ ] Worker redeploys a stopped/CRASHED service (tested against staging).
- [ ] Worker redeploys a deployment stuck in `DEPLOYING` > 15 min (simulated).
- [ ] Failure notification reaches the operator.
- [ ] Token and URL documented in `docs/RAILWAY_DEPLOYMENT.md`; rotation steps
      in `docs/AGENTS.md`.
- [ ] No change to the bot's own credentials.
