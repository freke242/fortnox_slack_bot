# 024 — Consider dropping the `/data` volume from production

**Status:** Open
**Priority:** P2
**Type:** Infrastructure / decision
**Related:** [022](022-external-dead-mans-switch.md) (retry a failed start),
[021](021-socket-mode-wedge-root-cause.md) (wedge),
[023](023-watchdog-in-process-reexec.md) (re-exec, no container restart)
**Depends on:** [027](027-single-writer-token-rotation.md) — **done in
v1.0.5** (advisory lock + post-lock re-read). The volume was what currently
made token rotation single-writer; the lock now provides that, so this ticket
can proceed.

## Idea

Detach the `fortnox_slack_bot-volume` (`/data`) from the production service.
The volume is the only remaining reason a production container start can hang,
and it may no longer be worth its cost.

## What is actually on it (checked 2026-12-29)

```
/data/fortnox_tokens.json   4163 bytes, rewritten at every token save
/data/lost+found            empty
28K used of 500 MB provisioned
```

There is nothing else. Tokens live in **Postgres** (`DATABASE_URL`, the
authoritative store); the file is a mirror.

## Why it is worth considering

Railway allows only one deployment to mount a volume at a time, so every
deploy or container restart has to wait for the old container to release
`/data`:

| Observation | Result |
|---|---|
| Production deploy 2026-12-29 06:09 | attach took **~57 s**, succeeded |
| Production restart 2026-12-29 02:30 | mount hung, deployment marked `CRASHED` and stopped after 35 s |
| Staging (no volume) SIGKILL restart | back in **~4 s** |

A failed start is not retried by the restart policy, so the volume is the one
component that can still turn a routine container start into an outage.
[022](022-external-dead-mans-switch.md) would retry it; dropping the volume
would remove the failure mode instead.

v1.0.2 already keeps the wedge path away from container restarts, so this is
only about deploys and any future manual restart.

## What changes if the volume is gone

- `RAILWAY_VOLUME_MOUNT_PATH` is unset, so `TokenManager.token_file` becomes
  `fortnox_tokens.json` in `/app`. `_write_to_db()` only mirrors to the file
  when the volume variable exists, so in practice **no file is written**.
- `load_stored_tokens()` reads Postgres, then falls back to the (now
  non-existent) file, then env. Behaviour is unchanged while the DB is up.
- Startup no longer waits for a volume attach.
- The deploy that detaches the volume still performs one final attach.

## Costs and risks

0. **Rotation concurrency (blocking).** Railway starts the new deployment
   while the old one still runs; with the volume gone, two processes can run
   the refresh scheduler during that window. Single-use Fortnox refresh tokens
   make that unsafe. [027](027-single-writer-token-rotation.md) must land
   first.
1. **No file fallback.** If the Postgres row disappears, recovery needs a
   fresh OAuth grant ([004](004-one-shot-token-bootstrap.md)) or an env seed.
   Today the volume file is a second copy. That copy is itself only as fresh
   as the last save, so it is a convenience more than a backup.
2. **`scripts/sync_tokens.sh` breaks.** It reads
   `/data/fortnox_tokens.json` over `railway ssh`. It would need to read the
   DB instead — e.g. a small Python one-liner inside the container that
   queries `fortnox_tokens` and prints JSON, which still writes the refresh
   token to a local file (same exposure as today).
3. **Detach itself is a deploy** and therefore a volume handover. Do it at a
   quiet moment, and keep the volume object (do not delete) for rollback.

## Plan if adopted

1. Confirm the DB row is the one in use:
   `SELECT updated_at FROM fortnox_tokens WHERE id=1;` matches the last
   refresh in the logs.
2. Rewrite `scripts/sync_tokens.sh` to read tokens from Postgres inside the
   container; test it *before* detaching.
3. Save a copy of `/data/fortnox_tokens.json` locally (chmod 600, shred after
   verification) in case the DB row is unexpectedly empty.
4. Detach the volume from the production service, redeploy.
5. Verify: no `Mounting volume` line, `Tokens read from database`, refresh
   succeeds, `/healthz` 200 version 1.0.2, and `/bot status` shows read/write
   + Postgres.
6. Watch one 50-minute refresh cycle and the next deploy (should now be
   seconds, like staging).
7. Keep the volume object for a couple of weeks, then delete it explicitly.

## Rollback

Reattach the volume to the service and redeploy. The file on it still holds
the token pair from the last save; the DB remains authoritative either way.

## Acceptance criteria

- [ ] Decision recorded: keep or drop, with the reason.
- [ ] If dropped: `sync_tokens.sh` works from Postgres; volume detached and
      the service starts without `Mounting volume`.
- [ ] Token rotation still verified after the change (`/healthz`
      `last_refresh_ms`, DB `updated_at` advancing).
- [ ] Volume object retained for rollback and deleted deliberately later.
- [ ] `docs/RAILWAY_DEPLOYMENT.md` and `docs/AGENTS.md` updated.
