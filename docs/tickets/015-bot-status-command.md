# 015 — `/bot status` health command

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `src/status_report.py`, `src/bot.py`, `tests/unit/test_status_report.py`,
`docs/RAILWAY_DEPLOYMENT.md`
**Depends on:** [009](009-healthz-endpoint.md), [012](012-staging-token-reload.md)

## Problem

`/healthz` (ticket 009) answers "is the bot healthy?" only over HTTP. Staging
has no public domain, so the only way to ask was `railway ssh`:

```bash
railway ssh --service staging -- python -c \
  "import urllib.request;print(urllib.request.urlopen('http://localhost:3000/healthz').read().decode())"
```

That is fine for an operator with the CLI, useless from a phone or for
anyone who just wants to know whether the bot that stopped answering
commands is in fact wedged (the bolt-python #1669 failure mode from
[001](001-socket-mode-watchdog.md)). The answer needed to be available in
Slack itself.

## Design

Extend the existing `/bot` command instead of registering a new slash
command: a new command needs a Slack app config change plus a reinstall in
every workspace, a subcommand needs nothing.

```
/bot status      (also: hälsa, halsa, health)
```

Output combines the `HealthState` snapshot — the same object `/healthz`
serves — with facts the HTTP endpoint deliberately omits:

- environment, branch and commit (from Railway's injected
  `RAILWAY_SERVICE_NAME` / `RAILWAY_GIT_BRANCH` / `RAILWAY_GIT_COMMIT_SHA`);
- storage mode and backend (`read-only · Postgres`, `read/write · file`);
- whether the 50-minute refresh loop is running (production) or disabled
  (staging, read-only);
- the configured admin alert target, so a broken `SLACK_ADMIN_CHANNEL_ID` is
  visible before an incident ([014](014-egress-hardening-and-alert-targets.md));
- last socket session, last token refresh and last read-only reload.

Formatting lives in `src/status_report.py` (`format_status`,
`format_uptime`, `format_timestamp`) — no Slack, no Fortnox, no DB, so it is
covered by fast unit tests. `/bot status` is ephemeral: only the invoker sees
it.

## Tasks

- [x] `src/status_report.py` with pure formatting helpers.
- [x] `/bot status|hälsa|halsa|health` branch in `handle_bot_command`; plain
      `/bot` keeps printing help, and the help text lists the subcommand.
- [x] `_status_text()` gathers the snapshot plus env/storage context; a
      failure reading storage info degrades to a missing field, never an
      error to the user.
- [x] Unit tests (`tests/unit/test_status_report.py`): uptime and timestamp
      formatting, connected/disconnected rendering, production vs read-only
      wording, empty snapshot.
- [x] Documented in `docs/RAILWAY_DEPLOYMENT.md` next to `/healthz`.
- [x] Deployed to staging and exercised with a real command.

## Acceptance criteria

- [x] `/bot status` replies within a second, ephemeral, no Fortnox call.
- [x] It shows a wedged socket as **nere** (disconnected), not "OK".
- [x] No token, secret or `DATABASE_URL` value is ever printed.
- [x] Removing `SLACK_ADMIN_CHANNEL_ID` shows `Adminlarm: ⚠️ inte
      konfigurerat` instead of failing silently.
- [x] Unit tests do not import Slack or Fortnox and stay under a second.

## Notes

- Keep the message short: it is read on a phone, during an incident.
- If more detail is ever needed, prefer a `/bot status verbose` variant over
  widening the default reply.
