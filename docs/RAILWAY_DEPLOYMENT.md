# Railway.app Deployment Guide

## Prerequisites
- GitHub account
- Railway.app account (free tier works)
- This repository pushed to GitHub

## Step-by-Step Deployment

### 1. Push to GitHub
```bash
git add .
git commit -m "Prepare for Railway deployment"
git push origin main
```

### 2. Create New Project on Railway

1. Go to https://railway.app
2. Click **"New Project"**
3. Select **"Deploy from GitHub repo"**
4. Choose your `fortnox_slack_bot` repository

### 3. Configure Environment Variables

In Railway dashboard, go to **Variables** tab and add:

**Required Variables:**
```
SLACK_BOT_TOKEN=xoxb-your-bot-token
SLACK_SIGNING_SECRET=your-signing-secret
SLACK_APP_TOKEN=xapp-your-app-token
FORTNOX_REFRESH_TOKEN=your-refresh-token
FORTNOX_CLIENT_ID=your-client-id
FORTNOX_CLIENT_SECRET=your-client-secret
```

**Important:** 
- Get these values from your local `.env` file
- Don't commit `.env` to GitHub!
- Railway will use these environment variables instead

### 4. Deploy

Railway will automatically:
- Detect Python project
- Install dependencies from `requirements.txt`
- Run `python -m src.bot` (from Procfile)

### 5. Verify Deployment

Check the **Logs** tab in Railway dashboard. You should see:
```
Starting Fortnox Slack Bot...
Initializing Fortnox connection...
Refreshing Fortnox access token...
✅ Found HoReCa price list with code: B
🔄 Refreshing price cache from price list B...
✅ Cached XX prices from HoReCa price list
✅ Fortnox Slack Bot is running!
```

## Features on Railway

✅ **Auto-refresh token**: Runs every 50 minutes automatically
✅ **Token rotation handling**: NEW - Bot saves refresh tokens to file (fixes invalid_grant error)
✅ **Always-on bot**: No server to manage
✅ **Auto-restart**: If bot crashes, Railway restarts it
✅ **Logs**: View all bot activity in Railway dashboard
✅ **Free tier**: Includes 500 hours/month (enough for 24/7 operation)

## Environments and Slack workspaces

Each Railway service has its **own Slack app**; tokens are never shared.

| Railway service | Slack workspace | Bot user | Notes |
|---|---|---|---|
| `production` | `beerium.slack.com` (Beerium) | `U09JCTXL29X` | read/write DB, owns token rotation |
| `staging` | `beerium-staging.slack.com` (display name `beerium-staging`, formerly `kensander.slack.com`) | `U09NMPNNCAH` | read-only DB (`staging_ro`), no token refresh |

- Renaming a workspace URL is cosmetic: it does **not** change bot/app
  tokens, so no Railway change or redeploy is needed.
- Verify the mapping at any time:

  ```bash
  # prints team + url for the token in the service's variables
  railway variables --service staging --json > /tmp/vars.json
  # then POST https://slack.com/api/auth.test with SLACK_BOT_TOKEN
  ```

- Never install a development/staging app in the Beerium (production)
  workspace: two apps receiving the same events cause duplicate or
  load-balanced replies.
- `beerium-develop` is not used by any service today. Staging doubles as the
  non-production workspace; run local drills/tests against it sequentially
  rather than maintaining a third workspace.

## Admin alerts (`SLACK_ADMIN_CHANNEL_ID`)

Alerts are sent when the bot hits a real problem: a startup token refresh that
never succeeds, a refresh **timeout** (Fortnox may have rotated the refresh
token), or the Socket Mode watchdog giving up after 180s. Normal operation is
silent — no alert means no failure.

The value may be either a **member ID** (`U…`) or a **channel ID** (`C…`/`G…`):

| Value | Who sees it | Needs |
|---|---|---|
| `U…` member ID | only that person, as a DM | nothing; Slack creates the DM |
| `C…`/`G…` channel | everyone in the channel | the bot must be a member |

`chat:write` is enough for both — no `im:write`, no `conversations.open`, no
reinstall.

### ⚠️ Never use the `D…` id from your own avatar

Clicking your own avatar and copying the "channel id" yields the ID of your
**self-DM** (the "You" conversation). It is structurally a DM channel, so
Slack shows a `D…` id, but **no bot can ever post into it** — the alert fails
with `channel_not_found`. The same is true for any `D…` id that belongs to a
different app or workspace.

A `D…` id is only valid when it is the DM between *this* app and that user.
Since an app-specific DM may not exist yet, prefer the `U…` member ID.

### Current values

| Service | `SLACK_ADMIN_CHANNEL_ID` | Resolves to | Verified |
|---|---|---|---|
| `production` | `U01QTV8UE6B` | `D09JCTXTFLZ` | 2026-12-22, test DM delivered |
| `staging` | unset (add `U09NMKF60CD`) | `D09P44XTBJM` | 2026-12-22, alert path tested |

Get your member ID with **avatar → Profile → ⋯ → Copy member ID** (it starts
with `U`). Changing the variable redeploys the service, which restarts the
bot — harmless, but it resets the staging soak clock.

To test the path without breaking anything, post once with the service's bot
token (this sends one DM, it does not start a second Socket Mode client):

```bash
railway variables --service production --json > /tmp/vars.json
# POST https://slack.com/api/chat.postMessage
#   channel = <member id>   text = "test alert"   (Bearer = SLACK_BOT_TOKEN)
```


## Token Management

Postgres is the authoritative token store. Production keeps the single
`fortnox_tokens` row (`id = 1`) and updates it on every refresh; Fortnox
rotates the refresh token on every refresh, so the stored pair is the only
live one. Since **v1.0.6** the production service no longer mounts the
`/data` volume (ticket 024). The volume only held a 4 KB mirror of this row
and could block a container start ("Mounting volume" hangs), which is the one
failure mode that could still turn a routine restart into an outage.

Token flow:

- **Startup**: read Postgres → fall back to a local file (absent in
  production now) → seed from `FORTNOX_*` env **only if storage is empty**.
- **Every 50 minutes**: refresh inside `pg_try_advisory_lock(0x464F5254)`
  (ticket 027), then save the rotated pair to Postgres. Without the volume
  variable set, no mirror file is written at all.
- **Redeploys**: the new container reads the row the old one wrote; the
  advisory lock plus post-lock re-read make an overlap safe.
- **Recovery**: if the row is lost, seed from env or re-run the OAuth grant
  (see troubleshooting below). The old volume file was only ever as fresh as
  the last save, so it was a convenience rather than a backup.

The volume object still exists in Railway for rollback; re-attaching it and
redeploying restores the old behaviour. See
[RAILWAY_VOLUME_SETUP.md](./RAILWAY_VOLUME_SETUP.md) (historical).

### Staging: read-only database role

`TOKEN_STORAGE_READONLY=true` is enforced by the app only. Staging shares the
production database and superuser credentials, so a bug or a script run with
the env var unset could still write and burn production's refresh token.

`scripts/create_readonly_db_role.py` creates a `staging_ro` role that can read
the token tables but cannot write (it also sets
`default_transaction_read_only=on` at the role level). The bot skips its
`CREATE TABLE` DDL when read-only, so a read-only role starts cleanly.

```bash
# 1. Create/update the role (run inside Railway; the DB host is private)
railway ssh --service production -- \
  env STAGING_RO_PASSWORD='<generated>' \
  python scripts/create_readonly_db_role.py

# 2. Get the DATABASE_URL for the new role
railway ssh --service production -- \
  env STAGING_RO_PASSWORD='<generated>' \
  python scripts/create_readonly_db_role.py --print-url

# 3. Set DATABASE_URL on the *staging* service to that URL
#    (keep TOKEN_STORAGE_READONLY=true), then redeploy staging.
```

The password lives only in the Railway variable store (and wherever your
secret manager keeps it). Re-running the script rotates it; update the staging
variable afterwards.

Verify from a staging shell:

```sql
SELECT count(*) FROM fortnox_tokens;      -- works
INSERT INTO fortnox_tokens (id, access_token, refresh_token)
  VALUES (1, 'x', 'y');                   -- must fail: read-only transaction
CREATE TABLE nope (id int);               -- must fail: no CREATE on schema
```

## Troubleshooting

### Bot not responding
- Check Railway logs for errors
- Verify all environment variables are set
- Make sure SLACK_APP_TOKEN is correct (Socket Mode)

### Token refresh fails (invalid_grant error)

The bot keeps the rotated refresh token in storage, so a restart alone will
not fix a dead token. The env variables are a **first-run seed only** and are
never written over existing storage.

1. Get a fresh pair (this invalidates the old grant):
   `./venv/bin/python scripts/get_fortnox_token.py`
2. Update `FORTNOX_ACCESS_TOKEN` / `FORTNOX_REFRESH_TOKEN` in Railway.
3. Replace the stored pair **once**:
   - Set the service's start command temporarily to
     `python scripts/bootstrap_tokens.py --replace`, deploy, and check the
     logs for `Tokens written to`; or
   - run it over `railway ssh` (add a key with `railway ssh keys add` first).
4. Remove the temporary start command and redeploy.
5. Check logs for "Access token refreshed successfully".

The script validates the env refresh token with Fortnox before writing, and
refuses to overwrite existing storage without `--replace`. A stale env token
therefore fails without touching the working one.

### Restoring tokens on a fresh environment

With empty storage (new database or volume) the bot seeds itself from
`FORTNOX_ACCESS_TOKEN` / `FORTNOX_REFRESH_TOKEN` on boot. No flag needed. Logs
show `Initializing ... storage from environment variables...`.

If you ever need to replace tokens manually without the bot running:

```bash
python scripts/bootstrap_tokens.py --dry-run   # show what would happen
python scripts/bootstrap_tokens.py --replace   # validate, write, rotate
```

### Rate limit errors
- Bot automatically handles rate limits
- Wait 3-5 minutes and try again
- Check logs for "Rate limit exceeded" messages

### Fortnox requests time out

Every Fortnox **data** request (articles, kegs, price lists) is bounded by a
connect/read timeout pair:

| Variable | Default | Meaning |
|---|---|---|
| `FORTNOX_HTTP_CONNECT_TIMEOUT` | `5` | seconds to establish TCP/TLS |
| `FORTNOX_HTTP_TIMEOUT` | `20` | seconds to receive the response |

A stalled call now surfaces as `⏱️ Fortnox svarade inte i tid` in Slack and a
WARNING with the endpoint, instead of blocking a Bolt handler thread forever
(or hanging the startup price-list load). It does not send an admin alert: a
single slow call is not an incident. The token refresh keeps its own, much
larger budget (45 s, see below) because a false timeout there can cost a
manual re-authorization.

### Rotation marker (`fortnox_token_rotation`)

Fortnox invalidates the old refresh token the moment a refresh succeeds. A
crash, deploy or failed write between the response and the database write
loses the grant. Production therefore writes a `pending` row **before** each
refresh and flips it to `done` after the rotated pair is saved:

```sql
SELECT state, started_at, finished_at, host, detail
FROM fortnox_token_rotation WHERE id = 1;
```

- `pending` and older than the refresh budget at startup: the previous attempt
  may have died in the window. The bot logs CRITICAL, sends one alert, and
  lets the startup refresh decide. Success clears it silently; `invalid_grant`
  makes the alert say **rotation loss confirmed** with the timestamps.
- A failed marker write makes the bot skip the refresh (fail closed) and
  retry in minutes, rather than rotate without a record.
- Staging (`staging_ro`) never writes this table; only production does.

## Manual Redeploy

To trigger a redeploy after code changes:
1. Push to GitHub
2. Railway auto-deploys on push, or
3. Click **"Deploy"** button in Railway dashboard

## Monitoring

Check Railway dashboard regularly:
- **Metrics**: CPU/Memory usage
- **Logs**: Bot activity and errors
- **Deployments**: History of all deploys

### Health endpoint (`/healthz`)

The bot serves a small HTTP endpoint on `$PORT` (default `3000`):

```bash
curl -s localhost:3000/healthz | jq
```

```json
{
  "status": "ok",
  "version": "1.0.1",
  "socket_connected": true,
  "last_session_established": "2026-12-22T08:10:04+00:00",
  "last_token_refresh": "2026-12-22T08:10:02+00:00",
  "last_token_reload": null,
  "last_refresh_ms": 221,
  "max_refresh_ms": 1234,
  "last_save_ms": 3,
  "refresh_timeout_ms": 45000,
  "uptime_seconds": 4213
}
```

- `200` while the Socket Mode session is connected, `503` otherwise.
- `/` returns a one-line text status.
- It exposes no tokens, environment values or internals.

**Refresh timing.** `last_refresh_ms` is the whole last refresh (request
plus storage write), `last_save_ms` the storage write alone and
`max_refresh_ms` the worst value since the process started.
`refresh_timeout_ms` is the budget the code actually uses. The interesting
number is not the HTTP round trip but the save: Fortnox invalidates the old
refresh token before we write the new pair, so a slow or failed write is the
window that can lose the grant. Collect at least a week (~200 samples at the
50-minute cadence) before changing the timeout; if the worst values grow,
**raise** the budget rather than shorten it.

To use it as a Railway health check: **Settings → Healthcheck Path →
`/healthz`**. Railway will then restart a container that reports degraded,
which is a second safety net behind the in-process watchdog (ticket 001).

The endpoint binds `0.0.0.0` and fails open: if the port is unavailable the
bot logs a warning and keeps running.

### Versioning

The bot version lives in exactly one place: `src/__init__.py`
(`__version__`). It is reported by `/bot status` and by `/healthz`
(`"version"` in the JSON), so the answer to "which build is this?" is
available without guessing from timestamps.

Release rule: bump `__version__` in the commit you release, then tag that
same commit:

```bash
# on main after the fast-forward
git tag -a v1.0.1 -m "v1.0.1: Socket Mode watchdog, reconnect backoff, read-only token reload"
git push origin v1.0.1
```

The Railway `commit` line in `/bot status` comes from
`RAILWAY_GIT_COMMIT_SHA`; the version comes from the code. Both are shown
because a version can be re-deployed with an extra commit on top, and a
commit alone does not tell you what was intended.

### `/bot status` (Slack-side health)

`/healthz` is HTTP only and staging has no public domain, so the same state is
also available from Slack:

```
/bot status
🟢 fortnox_bot — ansluten
• v1.0.1 · miljö `staging` · gren `staging` · commit `e538bc6`
• Socket Mode: ansluten sedan 2026-12-22 09:28:21Z
• Uptime: 18m 13s
• Tokenlagring: read-only · Postgres — senast läst 2026-12-22 09:31:53Z
• Tokenförnyelse: avstängd (produktionen äger rotationen)
• Adminlarm: `U09NMKF60CD`
• Kontrollerad: 2026-12-22 09:34:52Z
```

- `status` / `hälsa` / `health` are accepted; plain `/bot` still prints help.
- It reports the same `HealthState` snapshot as `/healthz` plus the storage
  mode, the admin alert target and the commit, and never exposes tokens.
- In production the refresh line carries the measured duration, e.g.
  `Tokenförnyelse: var 50:e minut — senast 2026-12-22 09:33:12Z (221 ms, max 1.2 s)`;
  the max is shown only once it differs from the last sample.
- Formatting lives in `src/status_report.py` so it is unit tested without
  Slack or network access.

