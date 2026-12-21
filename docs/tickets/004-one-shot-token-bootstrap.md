# 004 — One-shot token bootstrap script + runbook

**Status:** In progress
**Priority:** P0
**Branch:** `stability_fixes`
**Files:** `scripts/bootstrap_tokens.py` (new), `docs/RAILWAY_DEPLOYMENT.md`,
`docs/AGENTS.md`
**Depends on:** [003](003-remove-force-token-from-env.md)

## Problem

Removing `FORCE_TOKEN_FROM_ENV` removes the only way to deliberately replace
dead tokens in storage. We need an explicit, one-shot replace path that
cannot be left enabled by accident.

## Design

`scripts/bootstrap_tokens.py`:

- Reads `FORTNOX_*` from the environment / `.env` (same as the bot).
- Uses `TokenManager` so it works with database or file storage.
- Default mode: **seed only if storage is empty** (same semantics as
  startup).
- `--replace`: overwrite existing storage with the env pair.
- `--dry-run`: print what would happen, write nothing.
- Refuses to run when `TOKEN_STORAGE_READONLY=true`.
- After writing, validates the pair by performing **one** refresh and saving
  the rotated tokens (Fortnox rotates on refresh — do not validate without
  persisting the response).
- Exit codes: `0` success, `2` refused (existing storage without
  `--replace`), `1` failure.
- Never prints token values, only tails (last 4 chars) and lengths.

## Tasks

- [ ] Implement the script with `argparse`.
- [ ] Add a `TokenManager` helper if needed to clear/replace storage safely.
- [ ] Document the runbook:
      - **A. Empty storage:** set env vars, deploy — automatic seeding.
      - **B. Dead tokens:** re-authorize (`scripts/get_fortnox_token.py`),
        update Railway vars, then run
        `python scripts/bootstrap_tokens.py --replace` via a temporary
        Railway start command or `railway ssh` (add an SSH key first).
      - **C. Total lockout:** same as B, starting from a new Fortnox
        authorization.
- [ ] Document how to revert the temporary start command.
- [ ] Add a safety note: never run `--replace` with stale env values.

## Acceptance criteria

- [ ] Empty storage + valid env pair: seeds, refreshes, saves rotated tokens.
- [ ] Non-empty storage without `--replace`: exits 2, writes nothing.
- [ ] `--replace` with an invalid refresh token: exits 1, storage unchanged
      (refresh before write, or restore on failure).
- [ ] `--dry-run` never writes.
- [ ] No token material appears in output or logs.

## Verification

- Local file storage with a scratch `TOKEN_FILE`.
- Staging DB (read-only) refuses to run.

## Resolution (2026-12-21, partial)

- Implemented `scripts/bootstrap_tokens.py` with `--replace`, `--dry-run`,
  readonly refusal, storage-vs-env detection, refresh-then-save validation,
  and a fallback file if the storage write fails.
- Runbook added to `docs/RAILWAY_DEPLOYMENT.md`; `.env.example` and
  `docs/AGENTS.md` updated.
- Verified locally: existing storage → exit 2; dry-run → exit 0 and writes
  nothing; empty storage + missing credentials → exit 1; readonly → exit 2;
  empty storage seeds on `initialize_from_env()`.
- **Remaining:** exercise a real `--replace` against a fresh Fortnox grant
  (would burn the current token, so do it during the next authorized
  rotation) and confirm the rotated pair lands in DB + fallback file.

