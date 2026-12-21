# 003 — Remove `FORCE_TOKEN_FROM_ENV` override

**Status:** Done
**Priority:** P0
**Branch:** `stability_fixes`
**Files:** `src/bot.py`, `.env.example`, `docs/AGENTS.md`,
`docs/RAILWAY_DEPLOYMENT.md`
**Depends on:** [004](004-one-shot-token-bootstrap.md) (replacement path)

## Problem

When `FORCE_TOKEN_FROM_ENV=true`, every startup overwrites the live DB/volume
tokens with the `FORTNOX_*` environment values. Fortnox rotates the refresh
token on every refresh, so env values go stale within one cycle. Any restart
then replaces a working token with a burned one.

On 2026-12-21 this nearly caused exactly that: the DB token was fresh
(updated 14:25), while the env token was the Sep 8 snapshot. The flag was set
to `false` before redeploying.

## Tasks

- [ ] Delete the `FORCE_TOKEN_FROM_ENV` branch in `src/bot.py` startup.
- [ ] Keep `token_manager.initialize_from_env()` as the only seed path; it
      already skips when storage is not empty.
- [ ] Remove the variable from `.env.example` / docs; point recovery docs at
      [004](004-one-shot-token-bootstrap.md).
- [ ] Remove `FORCE_TOKEN_FROM_ENV` from the Railway production service
      (currently `false`, so deletion is safe).
- [ ] Log a clear line when storage is empty and seeding happens.

## Acceptance criteria

- [ ] `grep -rn FORCE_TOKEN_FROM_ENV src/` returns nothing.
- [ ] Empty storage (new DB/volume) still seeds from env and refreshes.
- [ ] Existing storage is never rewritten by a restart (verify with a
      deliberately stale env token: logs must say
      "Tokens already exist in storage, skipping initialization from env").
- [ ] A killed and restarted container keeps the same refresh token tail.

## Recovery when tokens are dead

See the runbook in [004](004-one-shot-token-bootstrap.md). The short version:
re-authorize, update the env vars (now harmless), then run
`python scripts/bootstrap_tokens.py --replace` once.

## Resolution (2026-12-21)

- Removed the `FORCE_TOKEN_FROM_ENV` branch from `src/bot.py`.
- `initialize_from_env()` now checks durable storage only via the new
  `TokenManager.load_stored_tokens()`; env fallback in `load_tokens()` is
  unchanged for runtime reads.
- Removed the variable from `.env.example`; AGENTS/RAILWAY/changelog updated.
- Verified: empty temp storage seeds from env and writes; a second call
  skips; existing storage is never overwritten.
- Railway production variable still exists (`false`); delete it when
  convenient — the code ignores it now.

