# 018 — Explicit timeouts on Fortnox API requests

**Status:** Done
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/fortnox_client.py`, `src/bot.py`, `tests/unit/`,
`docs/RAILWAY_DEPLOYMENT.md`
**Depends on:** none ([017](017-refresh-latency-instrumentation.md) is related
but independent)

## Problem

`FortnoxClient._make_request()` issues

```python
response = self.session.request(method=method, url=url, params=params, json=data)
```

with **no timeout argument at all**. `requests` then waits forever, so:

- a `/fat` or `/burk` command whose Fortnox call stalls blocks that Bolt
  handler thread indefinitely — Slack shows "operation timed out" and the
  thread never returns;
- the startup `initialize_price_lists()` call can hang the boot sequence with
  no bound (tokens are already saved by then, so no token loss, but the bot
  never becomes ready);
- nothing notices: the socket watchdog only watches Socket Mode, and
  `/healthz` reports `ok` while individual commands hang.

The refresh path is the *only* Fortnox call with a timeout today (45 s,
[017](017-refresh-latency-instrumentation.md)). The data path — the one users
actually wait on — has none.

## Design

- Add a connect/read timeout pair enforced on every request:
  `FORTNOX_HTTP_TIMEOUT` (read, default `20`) and
  `FORTNOX_HTTP_CONNECT_TIMEOUT` (default `5`), read once at import and used
  as `timeout=(connect, read)`. A tuple, not a single float, so a blackholed
  host fails fast instead of consuming the whole budget.
- Apply it in `_make_request()`; pagination fetches each page through
  `_make_request()`, so the per-page budget is inherited automatically.
- Raise a dedicated `FortnoxTimeoutError` (subclass of the existing
  `FortnoxRateLimitError`? no — of `RuntimeError`, like other client errors)
  carrying the endpoint and the budget, so callers can distinguish "Fortnox
  did not answer" from "Fortnox answered 4xx/5xx".
- Command handlers already wrap calls in `try/except Exception`; add a
  specific branch that replies in Swedish with something actionable rather
  than dumping a `requests` traceback, e.g.
  `⏱️ Fortnox svarade inte inom 20 s, försök igen om en stund.`
- Log one line per timeout at WARNING with the endpoint and duration; do not
  raise an admin alert (a single slow call is not an incident — the watchdog
  and startup alert cover the real outages).
- Document the variables in `docs/RAILWAY_DEPLOYMENT.md` → Troubleshooting.

## Tasks

- [x] `FortnoxTimeoutError` plus the timeout pair from env, parsed once.
- [x] Pass `timeout=` in `_make_request()`; confirm the pagination loop and
      `initialize_price_lists()` inherit it.
- [x] Friendly error branch in the `/fat`, `/fat-detaljerat`, `/burk`,
      `/burk-detaljerat` handlers.
- [x] Unit tests with a fake session: timeout is passed through for GET and
      POST, env override is honoured, `FortnoxTimeoutError` carries the
      endpoint, and the handler renders the friendly message.
- [x] Docs: the two variables, their defaults and what to do on timeouts.

## Acceptance criteria

- [x] No Fortnox request can block a thread longer than connect + read budget.
- [x] A stalled Fortnox is reported to the user as a timeout, not a traceback.
- [x] Normal calls are unaffected (defaults comfortably above observed
      latency: article pages return in well under a second).
- [x] Tests do not touch the network and stay under a second.
- [x] `/healthz` and the watchdog behaviour are unchanged.

## Verification

| Scenario | Expected |
|---|---|
| Normal `/fat` | unchanged reply, no new log noise |
| `FORTNOX_HTTP_TIMEOUT=1` against live Fortnox | `FortnoxTimeoutError` within ~1–5 s, friendly Slack message, WARNING log |
| Fortnox unreachable (bad host in a test) | fails after the connect budget, not forever |
| Startup price-list init stalls | boot continues to `Bolt app is running` after the bounded timeout, using the `SalesPrice` fallback |

## Notes

- Keep this separate from the 45 s refresh budget: a token refresh legitimately
  has a much larger budget than a page of articles, and conflating them would
  either slow commands or shrink the refresh margin that protects the grant.
- If a timeout ever correlates with 429s, revisit the retry policy rather than
  raising the budget.

## Shipped

Implemented on `stability_fixes` in `2453c7f`, deployed to the `staging`
service (deployment `c6945155`, 2026-12-22 09:57 UTC) for the pre-release
soak, and included in v1.0.1. See [011](011-release-v1-0-1.md) for the soak
window.
