# 006 — Stop logging token fragments

**Status:** Done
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

- [x] Remove the access-token prefix from the startup refresh log; log
      expiry and tail (last 4 chars) only, or nothing.
- [x] Audit `src/` and `scripts/` for other token/secret logging.
- [x] Keep the existing DB/file token-tail logs (last 4 chars) — they are
      useful and safe.

## Acceptance criteria

- [x] `grep -rnE "eyJ|xox[bpas]-|xapp-" src/ scripts/` shows no runtime
      logging of values.
- [x] Startup logs still identify which token was refreshed (tail only).
- [x] No functional change.

## Notes

Do not print refresh tokens at all, not even tails, outside the existing
status lines.

## Resolution (2026-12-22)

- `src/bot.py`: the two "New token: <prefix>..." lines now log
  `Token tail: ...abcd` only.
- `scripts/get_fortnox_token.py`: no longer prints the client-secret prefix,
  the authorization-code prefix, or token prefixes; the failure path no
  longer dumps full tokens. The `debug_curl_command.sh` dump (which embedded
  the base64 client id/secret) was removed.
- `scripts/refresh_token.py`: tail-only token log.
- `bootstrap_tokens.py` already used tails; DB/file status lines keep their
  4-char tails.
- Verified: `grep -rnE "eyJ|xox[bpas]-|xapp-" src/ scripts/` finds only the
  intentional prefix constants in `scripts/validate_config.py`.
