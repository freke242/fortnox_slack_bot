# 012 — Reload the access token from storage in read-only mode

**Status:** Open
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

- [ ] Add `update_access_token()` to `FortnoxClient`.
- [ ] Add a read-only token reload helper (TTL + 401 fallback) in `bot.py`.
- [ ] Wire it into command handlers (or a small wrapper around client calls)
      so paginated calls reuse the same token.
- [ ] Log reloads at INFO with token tail only, rate-limited to avoid spam.
- [ ] Ensure the reload path is a no-op unless
      `TOKEN_STORAGE_READONLY=true`.
- [ ] Unit test the reload decision with a fake token manager (no network).

## Acceptance criteria

- [ ] Staging handles a Fortnox command more than 90 minutes after startup
      without a restart.
- [ ] Staging logs show no token-endpoint calls and no `Tokens written`.
- [ ] Production performs no extra storage reads (read-only path only).
- [ ] A 401 triggers exactly one reload-and-retry, not a loop.
- [ ] The stored refresh token is never refreshed or rotated by staging.

## Notes

- Root cause is the shared-DB, single-client design; the v2.0.0 token pool
  addresses rotation more broadly, but this ticket keeps the current version
  useful for soaks and for running staging against live data.
- Keep the TTL short enough that a production rotation is picked up quickly,
  but long enough that a multi-page Fortnox fetch does not hammer Postgres.
