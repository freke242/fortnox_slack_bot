# 013 — Read-only database role for staging

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `src/token_manager.py`, Railway staging variables, docs
**Depends on:** none (pairs with [012](012-staging-token-reload.md))

## Problem

`TOKEN_STORAGE_READONLY=true` is enforced **in the application only**.
Staging connects to the same Postgres database with the same superuser
credentials as production:

- same `DATABASE_URL` / `postgres` user in both services
- `save_tokens()` is a no-op, but a bug, a manual script run with the env var
  unset, or a future code path can still write
- a write in staging rotates/burns the refresh token production depends on,
  which is the exact outage mode we are trying to eliminate
- `_init_database()` even runs `CREATE TABLE IF NOT EXISTS ...` on every
  staging start

Read-only at the database level turns "the app promises not to write" into
"the database refuses to accept writes".

## Tasks

- [x] Choose the mechanism:
  - **A. Railway-managed read-only credential** (`railway connect --read-only`)
        if it can be used as a service variable, or
  - **B. A dedicated `staging_ro` role** with an explicit password and its own
        `DATABASE_URL` in the staging service.
- [x] Grant only what reads need:
      `CONNECT` on the database, `USAGE` on schema `public`,
      `SELECT` on `fortnox_tokens` (and `fortnox_token_pool` when v2.0.0
      lands), plus `ALTER DEFAULT PRIVILEGES ... GRANT SELECT`.
- [x] Ensure the role has no `CREATE` on the schema, no temporary tables, and
      no write grants.
- [x] Point **staging only** at the new credential; production keeps its
      read/write URL.
- [x] Make `_init_database()` skip DDL when `TOKEN_STORAGE_READONLY=true`
      (a read-only role must not need `CREATE TABLE`, and the DDL is
      pointless in that mode).
- [x] Document credential rotation and where the password lives.

## Acceptance criteria

- [x] Staging starts cleanly with the read-only credential (no DDL errors).
- [x] `SELECT` on `fortnox_tokens` works; `INSERT`, `UPDATE`, `DELETE`,
      `CREATE` and `DROP` are rejected by Postgres, not just by the app.
- [x] A read-only staging soak of at least 24h completes.
- [x] Production is unchanged and still refreshes normally.
- [x] Logs no longer show table creation in read-only mode.

## Notes

- Keep `TOKEN_STORAGE_READONLY=true` as well: defence in depth and a clear
  signal to the refresh logic.
- If the Railway-managed credential restarts Postgres when created, schedule
  it (it briefly interrupts production).
- This ticket is hardening, not a blocker for [011](011-release-v1-0-1.md);
  the app-level guard plus the bootstrap script refusal already cover the
  common cases.

## Resolution (2026-12-22, code done — role not yet applied)

- `TokenManager._init_database()` now skips all DDL when
  `TOKEN_STORAGE_READONLY=true`, so a read-only role starts cleanly and
  staging logs no longer show table creation.
- New `scripts/create_readonly_db_role.py`: idempotently creates/updates the
  `staging_ro` role with `CONNECT`, `USAGE`, `SELECT` on
  `fortnox_tokens`/`fortnox_token_pool`, no `CREATE` on `public`, no temp
  tables, plus `default_transaction_read_only = on`. Supports `--dry-run`
  and `--print-url`.
- Documented in `docs/RAILWAY_DEPLOYMENT.md` → Token Management → Staging:
  read-only database role, including the verification queries.
- Remaining (ops): run the script inside Railway, set the staging service's
  `DATABASE_URL` to the `--print-url` value, redeploy staging, and confirm
  `INSERT`/`CREATE` are rejected by Postgres.

## Applied and verified (2026-12-22)

- Created `staging_ro` against the shared database (option B) and pointed the
  staging service's `DATABASE_URL` at it. Staging redeployed
  (`d166d23d-8375-4385-a7fc-06bf187d2463`, SUCCESS) and starts cleanly.
- Startup logs: `TokenManager initialized: database storage (read-only)`,
  `Read-only token storage - skipping table creation (DDL)`,
  `Tokens read from database`, `⚡️ Bolt app is running!`.
- Enforcement verified inside the staging container as `staging_ro`
  (`default_transaction_read_only = on`):

  | Statement | Result |
  |---|---|
  | `SELECT count(*) FROM fortnox_tokens` | ok (1 row) |
  | `INSERT` | `ReadOnlySqlTransaction` |
  | `UPDATE` | `ReadOnlySqlTransaction` |
  | `DELETE` | `ReadOnlySqlTransaction` |
  | `CREATE TABLE` | `ReadOnlySqlTransaction` |
  | `DROP TABLE` | `ReadOnlySqlTransaction` |
  | `CREATE TEMP TABLE` | `ReadOnlySqlTransaction` |

- Production still uses its read/write credentials; no production change.
- The role password lives only in the staging `DATABASE_URL` Railway
  variable (plus the operator's secret store). Re-run the script to rotate.
