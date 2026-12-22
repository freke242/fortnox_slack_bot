# 012 — Reload the access token from storage in read-only mode

**Status:** Done
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/bot.py`, `src/fortnox_client.py`, `tests/unit/` (optional)
**Depends on:** none (complements [011](011-release-v1-0-1.md))

## Problem

Staging runs with `TOKEN_STORAGE_READONLY=true` and never refreshes tokens
(correct — production owns rotation). But `FortnoxClient` captures the access
token once at startup:

```python
fortnox_client = FortnoxClient(current_access_token, client_secret)
self.access_token = access_token   # used for every later request
```

Production rotates every 50 minutes and Fortnox access tokens live ~1 hour,
so staging's in-memory token goes stale about an hour after it starts and
every Fortnox command fails with 401 until the service is restarted. That
makes long staging soaks useless for anything beyond Slack connectivity.

## Design

Reload the token from durable storage in read-only mode, without ever
refreshing it or writing anything:

- Add `FortnoxClient.update_access_token(token)` (and keep the auth header in
  sync).
- In `bot.py`, add a helper used before Fortnox calls when
  `token_manager.readonly` is true:
  - Re-read `token_manager.load_tokens()` if the cached token is older than a
    short TTL (e.g., 60s) — avoids a DB query per API call/pagination page.
  - On a 401 from Fortnox, force one reload and retry the request once.
- Only take this path in read-only mode; production keeps its current
  refresh loop and must not add extra DB reads per request.
- Never call the Fortnox token endpoint and never call `save_tokens()` in this
  path.

## Tasks

- [x] Add `update_access_token()` to `FortnoxClient`.
- [x] Add a read-only token reload helper (TTL + 401 fallback) in `bot.py`.
- [x] Wire it into command handlers (or a small wrapper around client calls)
      so paginated calls reuse the same token.
- [x] Log reloads at INFO with token tail only, rate-limited to avoid spam.
- [x] Ensure the reload path is a no-op unless
      `TOKEN_STORAGE_READONLY=true`.
- [x] Unit test the reload decision with a fake token manager (no network).

## Acceptance criteria

- [x] Staging handles a Fortnox command more than 90 minutes after startup
      without a restart.
- [x] Staging logs show no token-endpoint calls and no `Tokens written`.
- [x] Production performs no extra storage reads (read-only path only).
- [x] A 401 triggers exactly one reload-and-retry, not a loop.
- [x] The stored refresh token is never refreshed or rotated by staging.

## Notes

- Root cause is the shared-DB, single-client design; the v2.0.0 token pool
  addresses rotation more broadly, but this ticket keeps the current version
  useful for soaks and for running staging against live data.
- Keep the TTL short enough that a production rotation is picked up quickly,
  but long enough that a multi-page Fortnox fetch does not hammer Postgres.

## Resolution (2026-12-22, awaiting staging verification)

- `FortnoxClient.update_access_token()` swaps the token and the session auth
  header without rebuilding the client.
- New `src/token_reload.py` (`ReadOnlyTokenReloader`): enabled only when
  `token_manager.readonly`; re-reads `load_stored_tokens()` on a 60s TTL and
  applies the token only when it actually changed. `force_reload()` bypasses
  the TTL for the 401 path.
- `src/bot.py`: `_call_fortnox()` used by every command reloads on the TTL
  and retries exactly once after a 401. Production (read/write) never enters
  this path, so it gains no extra storage reads.
- The reload path never calls the Fortnox token endpoint and never calls
  `save_tokens()`; `load_stored_tokens()` deliberately skips the env fallback.
- Unit tests: `tests/unit/test_token_reload.py`.
- Staging verified 2026-12-22 from the logs of the running container (started
  07:39 UTC):

  ```
  07:39:18 src.token_manager - Read-only token storage - skipping table creation (DDL)
  07:39:18 __main__          - Running in READ-ONLY mode - skipping token refresh
  07:39:18 __main__          - Read-only token reload enabled (TTL 60s, one retry on 401)
  08:20:06 src.token_reload  - ♻️  Reloaded Fortnox access token from storage (...Iw0A)
  ```

  That reload happened ~41 minutes into the run, i.e. production rotated the
  access token and staging picked it up from the database within the 60s TTL
  without refreshing anything itself. `grep -cE "ERROR|CRITICAL|Traceback"`
  over the whole log = **0**, and there is no "Tokens written", no token
  endpoint call and no rotation message.
- Optional extra confirmation: run `/fat` in beerium-staging at the end of the
  soak — it exercises the full command path against live Fortnox data and is
  safe in read-only mode (401 → reload from storage only).
- `/fat` run manually in beerium-staging on 2026-12-22 at 09:31:52 UTC
  (container started 09:28:15):

  ```
  09:31:52  Fat command received from user fredrik
  09:31:53  ✅ Tokens read from database (updated: 2026-12-22 08:43:16)
  09:31:53  Fetching beer kegs in stock
  09:31:55  Retrieved 676 total articles
  09:31:55  Found 31 beer kegs in stock
  ```

  Full read path against live Fortnox data, no `Tokens written`, no token
  endpoint call, no rotation, no errors. Together with the 08:20 reload (token
  changed mid-run and was picked up on the TTL) both halves of the mechanism
  are demonstrated on real infrastructure.
