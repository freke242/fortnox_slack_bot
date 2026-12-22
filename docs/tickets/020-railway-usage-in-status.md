# 020 — Railway usage in `/bot status` (blocked: project tokens cannot query usage)

**Status:** Blocked
**Priority:** P2
**Branch:** `wip/railway-usage` (local only, not merged)
**Files (WIP):** `src/railway_usage.py`, `src/status_report.py`, `src/bot.py`,
`tests/unit/`
**Depends on:** [015](015-bot-status-command.md)

## Goal

Show the current Railway billing period in `/bot status`:

```
• Railway: $1.51 totalt · boten $0.30 (uppskattat $4.65, period 16 dec–16 jan)
```

with the snapshot kept in RAM (no file, no database), refreshed daily.

## Why it is blocked

Railway's usage data is only available from the authenticated public GraphQL
API. The whole point was to do this without putting a workspace-wide
credential in the bot, so the experiment tested the narrowest token type: a
**project token** for the production environment.

Result on 2026-12-22:

| Query | Project token |
|---|---|
| `projectToken { projectId environmentId }` (identity) | **OK** |
| `workspace(workspaceId) { customer { currentUsage billingPeriod } }` | `Not Authorized` |
| `usage(workspaceId, measurements, groupBy, startDate, endDate)` | `Not Authorized` |
| `estimatedUsage(workspaceId, measurements)` | `Not Authorized` |

So the token itself is valid; Railway simply does not authorize project
tokens for workspace usage. Railway documents workspace-scoped tokens for
these queries (and is ambiguous about project tokens, which this settles).

The alternatives all widen the credential:

- **Workspace token** — can act on every resource in the Beerium workspace,
  including the website project. Rejected by policy: the bot should not hold
  it.
- **Account token** — broader still. Rejected.
- **Dedicated Railway account with the Viewer role** + a workspace token for
  that account — reads the whole workspace but cannot mutate it. This would
  work, at the cost of a second member/seat and a workspace-wide read
  credential in the bot. Not adopted now.

The project token created for the experiment was deleted via
`projectTokenDelete` after the test; the local copy was shredded.

## What exists (on `wip/railway-usage`)

The implementation was written, unit tested (105 tests) and smoke-tested
against the live API using the operator's OAuth login:

```
total_dollars:       1.5141
estimated_dollars:   4.6541
bot_project_dollars: 0.2994
period:              2026-12-16 → 2027-01-16
```

It includes:

- `src/railway_usage.py`: GraphQL client that sends **only**
  `Project-Access-Token`, never `Authorization`; cost math matching the
  Railway CLI's unit prices; 24 h interval with a 15 min retry until the
  first success; in-RAM snapshot only.
- `/bot status` line with total, bot-project share, estimate and billing
  period; 36 h staleness marker; line omitted when no snapshot exists.
- Config: `RAILWAY_USAGE_TOKEN` + `RAILWAY_WORKSPACE_ID`, inert otherwise.
- Tests for headers, GraphQL/HTTP errors, estimate fallback, total fallback,
  bot share, staleness and money formatting.

The branch is kept so a future credential model does not need a rewrite.

## If revisited

1. Confirm the intended credential first, before any code:
   - dedicated Viewer account + workspace token (read-only by role), or
   - out-of-band reporting (local CLI / GitHub Action) that never puts the
     token in the bot.
2. Rebase `wip/railway-usage`; the only change needed for a workspace token
   is a deliberate switch from `Project-Access-Token` to
   `Authorization: Bearer`, with the blast radius documented.
3. Re-run the live check, then wire `RAILWAY_USAGE_TOKEN` /
   `RAILWAY_WORKSPACE_ID` and verify the line in `/bot status`.

## Notes

- Railway's billing period is not a calendar month (2026-12-16 21:01 UTC →
  2027-01-16 21:01 UTC here), hence "period" in the line.
- The website project was ~80% of the workspace total during the experiment,
  so the bot-project share is worth showing next to the total.
- No admin alert is appropriate for this metric; a stale marker in a status
  command is enough.
