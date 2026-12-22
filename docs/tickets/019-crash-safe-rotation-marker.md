# 019 — Crash-safe rotation marker (v2-lite)

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `src/token_manager.py`, `src/bot.py`, `tests/unit/`,
`docs/RAILWAY_DEPLOYMENT.md`
**Depends on:** [004](004-one-shot-token-bootstrap.md), [017](017-refresh-latency-instrumentation.md)

## Problem

Fortnox rotates the refresh token **server-side** the moment a refresh
succeeds: the token we hold stops working and a new one is issued in the
response body. Everything we do afterwards — parse, `save_tokens()`, update
the in-memory client — happens in a window where a crash, a deploy, a DB
error or a lost response destroys the grant permanently.

Today that failure is **silent and delayed**:

- the process dies or the save fails inside the window, with nothing recorded;
- the bot keeps running on its current access token (valid ≈1 h);
- up to 50 minutes later the next refresh returns `invalid_grant`, the startup
  path exits, Railway restarts, and the logs show a generic "run
  `get_fortnox_token.py`" message;
- nobody can tell *when* the rotation was lost or whether it is even the cause,
  because nothing was written down at the moment of the risky operation.

The full fix is the v2.0.0 token pool. This ticket is the cheap subset: make
the risky operation **recorded before it starts**, so its failure is detected
immediately and unambiguously.

## Design

A single-row marker table in the same Postgres database as the tokens:

```sql
CREATE TABLE IF NOT EXISTS fortnox_token_rotation (
    id                integer PRIMARY KEY DEFAULT 1,
    state             text        NOT NULL,   -- 'pending' | 'done'
    started_at        timestamptz NOT NULL,
    finished_at       timestamptz,
    old_token_sha256  text,                   -- first 12 hex chars, never the token
    host              text,                   -- RAILWAY_SERVICE_NAME / hostname
    detail            text                    -- e.g. 'scheduled', 'startup', 'fallback'
);
```

Protocol in `_do_refresh_fortnox_token()`:

1. **Before** the POST, upsert `state='pending'` with `started_at=now()`,
   `old_token_sha256`, host and reason. If this write fails, **do not call
   Fortnox** (fail closed) and schedule a short retry (≈2 minutes) instead of
   waiting for the next 50-minute cycle — we would otherwise run out of access
   token inside the hour.
2. After a successful `save_tokens()`, set `state='done'`, `finished_at`.
3. On startup (production only), read the marker before refreshing:
   - `pending` and older than the timeout budget → the previous attempt may
     have lost the grant. Log CRITICAL with the marker's timestamp and host,
     send one admin alert, then continue with the normal startup refresh.
   - The startup refresh is the arbiter: if it succeeds, the grant is fine and
     the marker is cleared to `done` (no second alert). If it fails with 4xx,
     the alert can now say **"rotation loss confirmed"** with the timestamp of
     the attempt that lost it, instead of a generic `invalid_grant`.

Read-only mode (staging) never refreshes, so it must never create or write
the marker — same guard style as the existing `_init_database()` skip.

## Tasks

- [x] Table creation guarded by `if self.readonly: return` (never DDL from
      `staging_ro`, which has no `CREATE`).
- [x] `mark_rotation_pending(reason)` / `mark_rotation_done()` in
      `TokenManager`; both return a bool, both log failures but never raise
      into the refresh path.
- [x] Wire into `_do_refresh_fortnox_token()` (scheduled, startup and
      env-fallback paths all count as one attempt).
- [x] Startup check + alert; make the 4xx startup failure message name the
      marker ("rotation loss confirmed at HH:MM UTC on `<host>`").
- [x] Short retry path when the marker cannot be written.
- [x] Unit tests with a fake connection: pending is written before the POST,
      done after the save, a failed marker write aborts the refresh, read-only
      mode writes nothing, stale pending is reported once.
- [x] Runbook entry in `docs/RAILWAY_DEPLOYMENT.md` → Restoring tokens: how to
      read the marker and what to do next.

## Acceptance criteria

- [x] No refresh can reach Fortnox without a `pending` row being written
      first.
- [x] A lost rotation is reported on the *next* start with a timestamp,
      not discovered 50 minutes later as a bare `invalid_grant`.
- [x] `staging_ro` is unaffected: staging starts clean with no write attempt
      and no error (proves read-only mode is intact).
- [x] A successful refresh clears the marker; repeated cycles leave exactly
      one row.
- [x] Nothing logs the refresh token, only a truncated SHA-256.
- [x] If the marker write fails, the bot does not rotate, and it retries in
      minutes rather than in 50.

## What this does not do

It does **not** recover a lost token — Fortnox keeps a single active grant per
app, so once the rotation is lost the only fix is a manual re-authorization
(`scripts/get_fortnox_token.py` → `scripts/bootstrap_tokens.py --replace`).
The v2.0.0 token pool is what shortens that recovery, by keeping more than one
usable refresh token. This ticket's value is turning a silent, delayed outage
into an immediate, precisely-timestamped one — and giving
[017](017-refresh-latency-instrumentation.md) a partner: 017 says how slow the
window is, 019 says whether we survived it.

## Notes

- Do not put the marker on the Railway volume while tokens live in Postgres:
  two sources of truth drift, and a fresh container with an empty volume would
  silently "recover".
- Keep the row small and single-row (`id DEFAULT 1`); this is a flag, not a
  history log. If history is ever wanted, write it to the application log
  instead.
- Revisit once v2.0.0 lands: the pool supersedes the marker, and the table
  should be dropped rather than left to rot.

## Shipped

Implemented on `stability_fixes` in `2453c7f`, deployed to the `staging`
service (deployment `c6945155`, 2026-12-22 09:57 UTC) for the pre-release
soak, and included in v1.0.1. See [011](011-release-v1-0-1.md) for the soak
window.
