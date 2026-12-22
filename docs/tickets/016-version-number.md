# 016 — Version number as a single source of truth

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `src/__init__.py`, `src/health.py`, `src/status_report.py`,
`src/bot.py`, `tests/unit/`
**Depends on:** [009](009-healthz-endpoint.md), [015](015-bot-status-command.md)

## Problem

The bot had no version at all. "Which build is running?" could only be
answered by guessing from deployment timestamps or by reading
`RAILWAY_GIT_COMMIT_SHA`, and nothing tied a commit to a release. When
production starts misbehaving after a deploy, the first question an operator
asks is "what version is this?" — and the answer was "a commit hash,
somewhere".

## Design

- `src/__init__.py` exports `__version__` — the single place a version is
  written. Nothing reads it from a Railway variable, so it cannot drift from
  the code.
- `src/bot.py` passes it into `HealthState(version=...)` and into
  `format_status(version=...)`.
- `/healthz` returns `"version": "1.0.1"` in its JSON snapshot, so a monitor
  (or a future Railway healthcheck log) records which build answered.
- `/bot status` renders it as `v1.0.1 · miljö staging · gren staging · commit
  e538bc6` — version *and* commit, because a version can be redeployed with
  an extra commit on top.
- Release rule (documented in `docs/RAILWAY_DEPLOYMENT.md` → Versioning): bump
  `__version__` in the release commit, then tag that commit `vX.Y.Z`.

## Tasks

- [x] `src/__init__.py`: `__version__ = "1.0.1"`.
- [x] `HealthState(version=...)` + `"version"` in `snapshot()`; the
      `/healthz` JSON carries it.
- [x] `format_status(version=...)` and the `/bot status` reply.
- [x] Unit tests: the health payload contains `version`; the status text shows
      `v1.0.1`; an unknown version is omitted instead of printing `vNone`.
- [x] Docs: versioning section + updated `/healthz` and `/bot status` samples.
- [ ] Tag `v1.0.1` on `main` when the release is fast-forwarded.

## Acceptance criteria

- [x] One place to change a version (`src/__init__.py`).
- [x] `/healthz` and `/bot status` both report it.
- [x] No secret, environment dump or config value is exposed by either.
- [x] A missing version degrades gracefully (`vNone` never rendered).

## Notes

- Bump the version in the same commit that is tagged; tagging a different
  commit reintroduces the guesswork this ticket removes.
- `main` is the release branch: tag there, not on `staging` (staging is
  rewritten during soaks).
- The v2.0.0 token-pool branch keeps its own numbering; do not let the two
  diverging version series collide — v2.0.0 stays reserved for that work.
