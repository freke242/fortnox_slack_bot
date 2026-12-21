# 006 — Stop logging token fragments

**Status:** Open
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `src/bot.py`, `scripts/get_fortnox_token.py`
**Depends on:** none

## Problem

Startup logs print part of the access token:

```
New token: eyJ0eXAiOi...
```

Railway retains logs, and token prefixes are unnecessary for debugging. The
OAuth helper also prints fragments of the authorization code and client
secret.

## Tasks

- [ ] Remove the access-token prefix from the startup refresh log; log
      expiry and tail (last 4 chars) only, or nothing.
- [ ] Audit `src/` and `scripts/` for other token/secret logging.
- [ ] Keep the existing DB/file token-tail logs (last 4 chars) — they are
      useful and safe.

## Acceptance criteria

- [ ] `grep -rnE "eyJ|xox[bpas]-|xapp-" src/ scripts/` shows no runtime
      logging of values.
- [ ] Startup logs still identify which token was refreshed (tail only).
- [ ] No functional change.

## Notes

Do not print refresh tokens at all, not even tails, outside the existing
status lines.
