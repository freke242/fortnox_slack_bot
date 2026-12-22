# 017 — Measure Fortnox token-refresh latency

**Status:** Done
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/bot.py`, `src/health.py`, `src/status_report.py`,
`tests/unit/`
**Depends on:** [007](007-startup-refresh-retries.md), [009](009-healthz-endpoint.md),
[015](015-bot-status-command.md), [016](016-version-number.md)

## Problem

The refresh call has a flat `timeout=45` (`src/bot.py:156`) and **nothing
measures how long it takes**. We therefore cannot say whether 45 s is a
generous budget or a coincidence, and a real timeout is the one failure that
can cost a manual re-authorization: Fortnox invalidates the old refresh token
server-side when it rotates, so if the response is lost the new token is gone.

A one-off probe on 2026-12-22 from the production container (POST to
`/oauth-v1/token` with a deliberately invalid refresh token — same host, TLS
and network path, no chance of rotating the real grant) returned:

```
400 invalid_grant in 220 ms / 218 ms / 223 ms
```

That suggests ~200× margin, but it measures the *error* path only. It says
nothing about the interval that actually loses tokens:

```
Fortnox invalidates the old token → response in flight → we save the new one
        (already done server side)     (can be lost)        (can fail)
```

What matters is **response-received → token-persisted**, and today neither
that nor the request duration appears anywhere.

## Design

One constant, three measurements, two surfaces.

- `REFRESH_TIMEOUT_SECONDS = 45` becomes the single source of truth: used by
  the `requests.post(...)` call *and* quoted in logs and `/healthz`, so the
  budget can never drift from the value in use.
- Around the POST in `_do_refresh_fortnox_token()` (and the env-fallback POST):
  - `request_ms` — the HTTP round trip,
  - `save_ms` — `token_manager.save_tokens()` (the window that can lose the
    grant),
  - `total_ms` — `t0` to persisted.
- Logging:
  - success: `⏱️ Fortnox refresh ok in 218 ms (0.5% of the 45000 ms budget), saved in 3 ms`
  - slow: at ≥25% of the budget →
    `⚠️ Fortnox refresh slow: 12340 ms (27% of the 45000 ms budget)`
  - slow save: at ≥2 s → warning naming the storage backend.
- `HealthState` gains `last_refresh_ms`, `max_refresh_ms`, `last_save_ms`,
  `refresh_timeout_ms` (set through `mark_token_refresh(...)`, lock held as
  today). They appear in `/healthz` and in `/bot status`:
  `Tokenförnyelse: var 50:e minut — senast 09:33:12Z (218 ms, max 1.2 s)`.
- Sample cadence is the scheduler's 50 minutes (~29/day) plus every startup,
  so a week yields ~200 samples — enough for p99 and max. Keep `max_refresh_ms`
  for the process lifetime so a rare spike survives in `/bot status` without
  log archaeology.

## Tasks

- [x] Introduce `REFRESH_TIMEOUT_SECONDS` and use it in both POSTs.
- [x] Time request / save / total; emit the success line every refresh.
- [x] Warnings at 25% of the budget and at a 2 s save (no alert spam: warn on
      the log, the existing admin alert stays reserved for failures).
- [x] `HealthState.mark_token_refresh(...)` accepts the measurements; add the
      four keys to `snapshot()` (update `test_payload_has_no_secret_fields`).
- [x] `/bot status`: show last and max refresh duration when known.
- [x] Unit tests: formatting of ms and percentages, thresholds, snapshot
      fields, and that `/bot status` omits the line before the first refresh.
- [x] Document in `docs/RAILWAY_DEPLOYMENT.md` → Monitoring, and record the
      probe result as the baseline.

## Acceptance criteria

- [x] Every successful refresh logs one line with the duration and the share
      of the budget used.
- [x] `curl /healthz` exposes `last_refresh_ms`, `max_refresh_ms`,
      `last_save_ms`, `refresh_timeout_ms`.
- [x] `/bot status` answers "how long did the last refresh take, and the
      worst?" without reading logs.
- [x] No token, secret or SQL is logged; only durations.
- [x] Unit tests stay under a second and import neither Slack nor Fortnox.

## Decision rule once data exists

- Warn threshold stays at 25% of the budget (≈11 s) — reaching it is a signal
  to re-examine, not to change anything yet.
- If the observed p99.9 exceeds ~5 s, **raise** the timeout (90–120 s) rather
  than shorten it: a slow-but-received refresh costs seconds, a false timeout
  can cost a manual re-auth.
- If timeouts never appear but `save_ms` spikes, the risk is in the storage
  path, which is [019](019-crash-safe-rotation-marker.md) territory, not a
  timeout problem.
- Collect at least a week (≈200 samples) before changing the constant;
  Fortnox maintenance windows are exactly the outliers worth catching.

## Notes

- The probe (bogus `refresh_token` → `400 invalid_grant`) is safe and
  repeatable as a quick network baseline; it must never be sent with the real
  refresh token outside the bot's own refresh path.
- v2.0.0's token pool remains the full answer to rotation loss. This ticket
  produces the evidence that says how much of the risk is timeout-related
  (probably very little) and how much is crash/save-related.

## Shipped

Implemented on `stability_fixes` in `2453c7f`, deployed to the `staging`
service (deployment `c6945155`, 2026-12-22 09:57 UTC) for the pre-release
soak, and included in v1.0.1. See [011](011-release-v1-0-1.md) for the soak
window.
