# 027 — Single-writer token rotation (Postgres advisory lock) (phase 2a)

**Status:** Open
**Priority:** P1
**Type:** Correctness
**Phase:** 2a — **prerequisite for [024](024-consider-dropping-data-volume.md)**
**Depends on:** nothing
**Blocks:** [024](024-consider-dropping-data-volume.md)

## Problem

The `/data` volume currently serialises deploys as a side effect: only one
deployment can mount it, so two token-refreshing processes never coexist.
Removing the volume removes that safety net.

Railway starts the new deployment while the old one is still running and only
sends `SIGTERM` to the old one once the new one is healthy (default overlap
`RAILWAY_DEPLOYMENT_OVERLAP_SECONDS=0` does not prevent that startup overlap;
default drain `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=0`). For a short window
two processes can therefore both run the 50-minute refresh scheduler.

Fortnox refresh tokens are **single-use**: if both processes refresh, the
second one presents a token Fortnox has already rotated away → `invalid_grant`
and a manual re-authorisation. The rotation marker ([019](019-crash-safe-rotation-marker.md))
only reports the loss after the fact.

There is no `expires_at` column today; freshness is inferred from
`updated_at`.

## Proposed change

Around every refresh:

1. Open a dedicated Postgres connection and take a session-level advisory
   lock: `SELECT pg_try_advisory_lock(<fixed key>)`.
   - If it is **not** acquired, another process is refreshing: skip this
     cycle (log once, do not call Fortnox).
   - Session-level, so a killed holder releases it automatically when
     Postgres reaps the backend. Never use a transaction-level lock for this
     (the HTTP call would sit outside the transaction anyway).
2. After acquiring, **re-read `fortnox_tokens`**. If `updated_at` is newer
   than the value this process last saw, another process already rotated:
   adopt the stored pair, update the client, skip the HTTP call.
3. Mark the rotation (`pending`), refresh, persist (`done`), then release the
   lock in a `finally`.

Keep the existing [019](019-crash-safe-rotation-marker.md) marker: the lock
prevents double-spend, the marker reports a crash between request and save.

### Why not rely on `updated_at` alone

A read-then-write race is still possible without the lock; the update is not
atomic with the decision to refresh. The lock makes "decide + refresh + save"
a single-writer critical section.

## Design notes

- Fixed key, e.g. `pg_try_advisory_lock(0x464F5254)` ("FORT"); document it so
  future tooling does not collide.
- The lock connection must be held for the whole refresh (a few hundred ms,
  worst case 45 s). Do not reuse the short-lived `with self._db()` pattern
  from `save_tokens`.
- If Postgres is unreachable, do not refresh (fail closed): a refresh without
  a durable write is the exact loss we are avoiding.
- Read-only staging must never take the lock or refresh — guard on
  `not self.readonly` as today.
- Optional but useful: expose `rotation_lock` state in `/healthz` or at least
  log `refresh skipped: lock held by another process`.

## Tests

- Fake DB/connection: lock acquired → refresh runs once, marker written.
- Lock not acquired → no HTTP call, no marker change, one log line.
- `updated_at` newer than cached → tokens adopted, no HTTP call.
- Lock released on exception (finally).
- Read-only mode never locks.

## Acceptance criteria

- [ ] Advisory lock + post-lock re-read implemented and unit tested.
- [ ] Staging (read-only) unaffected.
- [ ] Two concurrent refresh attempts in a test harness result in **one**
      Fortnox call, the second adopting the stored pair.
- [ ] Documented in `docs/AGENTS.md` next to the rotation marker.
- [ ] [024](024-consider-dropping-data-volume.md) can proceed.
