# 008 — Ignore `fortnox_token_pool.json` in `.gitignore`

**Status:** Open
**Priority:** P1
**Branch:** `stability_fixes`
**Files:** `.gitignore`
**Depends on:** none

## Problem

The working tree contains `fortnox_token_pool.json` with real token material
(created by the v2.0.0 work). On `main`, `.gitignore` only covers
`fortnox_tokens.json` and `.env`, so the pool file shows up as untracked.
A careless `git add -A` would commit live tokens.

## Tasks

- [ ] Add `fortnox_token_pool.json` to `.gitignore`.
- [ ] Confirm `fortnox_tokens.json`, `.env`, `*.tmp` token files are still
      ignored.
- [ ] Do not delete the local file (it is used by the v2.0.0 branch).

## Acceptance criteria

- [ ] `git status` is clean with the pool file present on disk.
- [ ] `git check-ignore -v fortnox_token_pool.json` points at `.gitignore`.
- [ ] No token files are tracked: `git ls-files | grep -i token` returns
      nothing.

## Notes

This is a local-safety fix only; production still uses the database.
