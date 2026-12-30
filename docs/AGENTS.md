# 🤖 Agent Documentation

This file contains important context and commands for AI coding agents working on this project. It helps maintain consistency across sessions and provides quick reference for common tasks.

---

## 🍺 **IMPORTANT: Business Context**

**This is a CRAFT BREWERY inventory system.**

⚠️ **Critical Guidelines for AI Agents:**

1. **Never use mainstream/commercial beer brands** (e.g., Carlsberg, Tuborg, Heineken) or craftwashing brands (e.g., Brutal Brewing) in examples or documentation
2. **This brewery produces high-quality craft beer** - treat it with respect in all communications
3. **Use appropriate craft beer examples:**
   - Beerium (e.g., "Beerium ISWID 6.5%" / "I'll Sleep When I'm Dead")
   - Stigbergets Bryggeri
   - Omnipollo
   - Or generic craft styles: "Imperial Stout 8.5%", "Hazy IPA 6.5%", "Sour Ale 4.2%"
4. **Context matters:** This is about artisanal brewing, unique flavors, and craft beer culture
5. **Documentation examples** should reflect the quality and craftsmanship of the products
6. **Avoid craftwashing:** Some brands appear craft but are owned by large commercial breweries

**Why this matters:** Using commercial beer brands in a craft brewery context is disrespectful to the business and the craft beer industry. Always maintain awareness of the business domain.

---

## 🔧 Development Environment

### Virtual Environment
This project uses a Python virtual environment located at `./venv/`

**Important**: Always use the venv Python interpreter when running scripts:
```bash
./venv/bin/python <script_name>.py
```

**Do NOT use**:
- `python` (not installed on this system)
- `python3` (uses system Python, missing dependencies)

### Versioning

`src/__init__.py` holds `__version__` — the only place a version is written.
It is reported by `/healthz` and `/bot status`; never duplicate it in an env
var. Release rule: bump it in the commit you release, fast-forward `main`,
then tag that commit (`git tag -a v1.0.1 -m "..." && git push origin v1.0.1`).
Tag `main`, not `staging` — staging history is rewritten during soaks.

### Required Dependencies
All Python dependencies are installed in the virtual environment. If you need to install new packages:
```bash
./venv/bin/pip install <package_name>
./venv/bin/pip freeze > requirements.txt  # Update requirements
```

---

## 🧪 Testing

### Unit tests (no network, no credentials)

```bash
./venv/bin/python -m unittest discover -s tests/unit -v
```

Covers the socket watchdog, reconnect backoff, startup refresh retries,
health endpoint, read-only token reloader, deploy-safe shutdown and the
watchdog re-exec budget. These must stay fast (<1s) and must not import Slack
or Fortnox clients.

### Watchdog drill (local Docker only)

Railway containers have no `CAP_NET_ADMIN`, so the fault must be injected
locally:

```bash
# env file: staging Slack tokens, dummy FORTNOX_* values,
# TOKEN_STORAGE_READONLY=true, no DATABASE_URL; chmod 600, delete afterwards
# exec mode (v1.0.2+): MODE=exec THRESHOLD=30 asserts a re-exec with no
# container restart; the default MODE=exit asserts exit code 42
DRILL_ENV_FILE=/tmp/drill.env ./scripts/drill_watchdog.sh

# deploy-safe shutdown: Python is PID 1, `docker stop -t 45` exits 0 quickly
# and logs the SIGTERM drain. Works with stale Slack tokens (never connects).
MODE=sigterm DRILL_ENV_FILE=/tmp/drill.env ./scripts/drill_watchdog.sh

# sustained cut (90s, below the 180s watchdog): traffic is rejected with
# TCP resets, then restored; the client must reconnect on its own and leave
# exactly one receive session. Needs live Socket Mode credentials.
MODE=recover DRILL_ENV_FILE=/tmp/drill.env ./scripts/drill_watchdog.sh
```

The script runs the production image with `--cap-add=NET_ADMIN`, allows
`api.slack.com` so the admin alert can still be sent, cuts the rest of
`:443`, and expects the selected mode's outcome. It never touches the
database or the Fortnox API.

The local `.env` Slack tokens are invalid (`invalid_auth`). Drills that need
a live Socket Mode session (`MODE=recover`) must use the staging credentials,
fetched to a temp file, `chmod 600`, and deleted/shredded afterwards. Docker
access on this machine needs `newgrp docker` in the shell (there is no `sg`).

### Test Fortnox API Connection
To test the Fortnox API integration:
```bash
./venv/bin/python test_fortnox.py
```

**Expected Output**:
- ✅ Successfully retrieves all articles from Fortnox (with pagination)
- ✅ Filters articles that are in stock
- ✅ Displays sample articles

### Run the Bot
To start the Slack bot:
```bash
./venv/bin/python -m src.bot
```

The bot must be running for Slack commands to work.

---

## 📁 Project Structure

```
fortnox_slack_bot/
├── src/                        # Source code package
│   ├── bot.py                 # Main Slack bot application
│   ├── fortnox_client.py      # Fortnox API client (with pagination)
│   ├── token_manager.py       # Token persistence handler
│   ├── socket_watchdog.py     # Restarts the process when Socket Mode wedges
│   ├── process_restart.py     # In-place re-exec (fresh OpenSSL/socket state)
│   ├── shutdown.py            # SIGTERM drain-on-deploy handler
│   ├── reconnect_backoff.py   # Exponential backoff for handler restarts
│   ├── startup_refresh.py     # Bounded retries for startup token refresh
│   ├── token_reload.py        # Read-only token reload (staging)
│   ├── refresh_metrics.py     # Refresh timing + warning thresholds (pure)
│   ├── status_report.py       # /bot status text (pure, unit tested)
│   └── health.py              # /healthz endpoint
├── tests/                      # Test suite
│   ├── unit/                  # Fast stdlib unittest suite (no network)
│   ├── test_fortnox.py        # API connection test
│   ├── test_horeca_lookup.py  # HoReCa price list test
│   └── test_*.py              # Other tests
├── scripts/                    # Utility scripts
│   ├── get_fortnox_token.py   # OAuth token generator
│   ├── bootstrap_tokens.py    # Seed/replace stored tokens from env (one-shot)
│   ├── create_readonly_db_role.py  # staging_ro Postgres role for staging
│   ├── refresh_token.py       # Manual token refresh
│   └── setup.sh               # Initial setup script
├── docs/                       # Documentation
│   ├── QUICKSTART.md          # Getting started guide
│   ├── FORTNOX_SETUP.md       # Fortnox API setup
│   ├── RAILWAY_DEPLOYMENT.md  # Railway deployment
│   └── *.md                   # Other documentation
├── deployment/                 # Deployment configuration
│   ├── Dockerfile             # Docker configuration
│   ├── entrypoint.sh          # Container entrypoint
│   └── docker-compose.yml     # Local Docker setup
├── requirements.txt            # Python dependencies
├── .env                        # Environment variables (not in git)
├── .env.example               # Environment template
├── fortnox_tokens.json         # Persistent token storage (not in git, auto-created)
└── venv/                       # Virtual environment (not in git)
```

### 🚂 Railway Deployment

This project uses **Dockerfile** for Railway deployment. 

**⚠️ IMPORTANT**: If you add new Python files that are needed at runtime:
- Update the `COPY *.py .` line in `Dockerfile` if files are in subdirectories
- Or add specific `COPY` commands for new files
- Railway only includes files explicitly copied in the Dockerfile

**Example**: When `token_manager.py` was added, the Dockerfile needed updating from:
```dockerfile
COPY app.py .
COPY fortnox_client.py .
```
to:
```dockerfile
COPY *.py .
```

#### ⚠️ Railway CLI: always capture output to a file (SIGABRT on EPIPE)

`railway` is a Rust binary built with `panic=abort`. Rust ignores `SIGPIPE`,
so when the read end of its stdout closes early the next `println!` panics
and aborts the process. A coredump from 2026-12-30 contains the exact panic:

```
thread 'main' panicked at library/std/src/io/stdio.rs:1209:9:
failed printing to stdout: Broken pipe (os error 32)
```

The API call had already succeeded and the full JSON response was still in
memory — the crash happened only while **printing** it. So:

- a crash does **not** mean the Railway operation failed (for read-only
  commands it definitely succeeded);
- for a mutating command (`redeploy`, `volume detach`, variable updates) the
  action may already be applied even though the CLI aborted;
- the shell reports the *consumer's* exit status, so `railway … | head`
  looks successful while you got a truncated slice and a core file.

This is upstream [railwayapp/cli#1126](https://github.com/railwayapp/cli/issues/1126)
(related #1399, fix PR [#1401](https://github.com/railwayapp/cli/pull/1401)),
not an Omarchy or system problem. Until the fix ships, treat this as a hard
rule:

**Redirect every `railway` invocation to a file, then read the file.**
Do not pipe it, even for `railway status`, and never into `head`, `grep -q`,
`grep -m`, `less`, or anything else that can exit before EOF.

```bash
railway status > /tmp/railway.status 2>&1
cat /tmp/railway.status          # or grep/head the FILE, not the CLI

railway deployment list --service staging > /tmp/railway.out 2>&1
head -4 /tmp/railway.out
```

`$(railway …)` command substitution is safe (the shell reads to EOF), but a
file is easier to inspect after a failure. Piping through `cat` or `tee`
also reads to EOF, but there is no reason to risk it.

If an existing script must pipe, fail loudly on the producer rather than the
consumer:

```bash
set -o pipefail
railway logs --service staging --since 10m | head -20
echo "${PIPESTATUS[0]}"   # 134/SIGABRT => truncated output, CLI crashed
```

Do not use `railway logs` without `--since`/`--lines`: it streams forever and
will fill a redirected file.

Core dumps land in `/var/lib/systemd/coredump/core.railway.*.zst` and are
harmless. They need root to remove:

```bash
sudo rm -f /var/lib/systemd/coredump/core.railway.*.zst
# or (removes all older than a day):
sudo coredumpctl vacuum --no-pager
```

On this machine `railway` resolves through mise to npm `@railway/cli`
(currently 5.91.2); there is only one install. The bug is in the CLI's print
path, so check `railway --version` before assuming a fix is present.

#### Restart policy must be `ALWAYS`

Both services are set to `restartPolicyType: ALWAYS`.

Since v1.0.2 the watchdog normally **re-executes the process in place**
(`WATCHDOG_RESTART_MODE=exec`, the default), so no container restart is
involved. `ALWAYS` is still required for the fallback path: with
`WATCHDOG_RESTART_MODE=exit` (or if `execv` fails or the re-exec budget is
exhausted) the process exits **42**
and the platform must start a fresh container. With `ON_FAILURE` the retry
budget is finite (staging max 3, production max 10) and the service is left
stopped once it is used up — how staging was down for 18 h on 2026-12-28.
`ALWAYS` alone is not sufficient either: on 2026-12-29 Railway stopped the
production deployment anyway when the replacement container hung on the
volume mount.

To check (read-only):

```bash
railway api 'query($id: String!){ project(id:$id){ environments { edges { node { name serviceInstances { edges { node { serviceId restartPolicyType restartPolicyMaxRetries } } } } } } } }' \
  --var 'id="a3ea3c9c-358e-45f5-bed0-dab2adf5e666"' > /tmp/policy.json
```

To change, use the `serviceInstanceUpdate` mutation with
`{"restartPolicyType":"ALWAYS"}`; the enum values are `ALWAYS`, `ON_FAILURE`,
`NEVER`.

Both services also use the HTTP healthcheck `/healthz` (`healthcheckType`
`HTTP`, default timeout). `/healthz` answers **200 only while the socket is
connected and 503 while it is down**, so a deaf-but-alive process is visible
to the platform even before the 180 s watchdog fires. `healthcheckPort` is
only accepted for TCP checks — do not set it for HTTP; Railway uses the
service's own port.

#### Deploy-safe shutdown (drain 45 s)

Since v1.0.3 the entrypoint drops privileges with `setpriv`, so **Python is
PID 1** and receives `SIGTERM` directly. Previously PID 1 was `su`, which does
not forward the signal, so a deploy could kill a Fortnox rotation after
Fortnox had rotated the refresh token but before it was saved.

`src/shutdown.py` installs the `SIGTERM` handler before startup:

- sets the shutdown flag (no new refresh may start),
- waits up to **40 s** for the in-flight refresh (`_refresh_lock.locked()`),
- exits with `os._exit(0)`; a second signal exits **130** immediately.

Both services set `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` to **45** (the
platform default is 0, which would SIGKILL before the handler can act). Set
it with `serviceInstanceUpdate`:

```graphql
mutation($env: String!, $serviceId: String!, $input: ServiceInstanceUpdateInput!) {
  serviceInstanceUpdate(environmentId: $env, serviceId: $serviceId, input: $input)
}
# input: { "drainingSeconds": 45 }
```

The watchdog re-exec is budgeted in the environment: **3 execs per 30
minutes** (`WATCHDOG_EXEC_COUNT` / `WATCHDOG_LAST_EXEC_EPOCH`). Beyond that
the process logs CRITICAL and exits **42**, so a silent exec loop becomes a
visible crash. The health server is closed before `execv` so the new image
can rebind `$PORT`.

#### Checking production and staging

Capture Railway output to a file first, then trim (see the SIGPIPE note
above). Run the same block with `--service staging` for staging.

```bash
# 1. Which code is live? (newest first; meta.commitHash identifies the build)
railway deployment list --service production --json > /tmp/dep.json 2>&1
python3 - <<'PY'
import json
for x in json.load(open("/tmp/dep.json"))[:3]:
    print(x["status"], (x.get("meta") or {}).get("commitHash", "")[:7], x["id"])
PY

# 2. Is the bot alive and connected? (inside the container; PORT is 3000)
railway ssh --service production -- python -c "import json,os,urllib.request; p=os.environ.get('PORT','3000'); print(json.dumps(json.load(urllib.request.urlopen('http://127.0.0.1:'+p+'/healthz'))))" > /tmp/health.json 2>&1
cat /tmp/health.json

# 3. Logs for the running deployment (--since disables streaming; the full
#    deployment id is required)
railway logs --service production --deployment <full-id> --since 30m > /tmp/log 2>&1
grep -E "Tokens read from database|Refreshing|Socket Mode client|Bolt app|CRITICAL|ERROR|Mounting volume" /tmp/log

# 4. Token row, rotation marker and advisory locks
cat > /tmp/token_state.py <<'PY'
import os, psycopg2
c = psycopg2.connect(os.environ["DATABASE_URL"])
cur = c.cursor()
cur.execute("SELECT to_char(updated_at,'YYYY-MM-DD HH24:MI:SS'), right(refresh_token,3) FROM fortnox_tokens WHERE id=1")
print("tokens:", cur.fetchone())
cur.execute("SELECT state, host, detail, to_char(finished_at,'YYYY-MM-DD HH24:MI:SS') FROM fortnox_token_rotation WHERE id=1")
print("marker:", cur.fetchone())
cur.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory'")
print("advisory_locks_held:", cur.fetchone()[0])
c.close()
PY
railway ssh --service production -- python - < /tmp/token_state.py > /tmp/token_state.out 2>&1
cat /tmp/token_state.out

# 5. Volume state (production should have none; Postgres keeps its own)
railway volume list --json > /tmp/vol.json 2>&1
python3 - <<'PY'
import json
for v in json.load(open("/tmp/vol.json"))["volumes"]:
    print(v["name"], "|", v.get("serviceName"), "|", v["status"], "|", v["mountPath"])
PY
```

Healthy production (v1.0.6+):

- newest deployment is `SUCCESS` at the commit that is `origin/main`
- `/healthz` → `status: ok`, `socket_connected: true`, `version` matches
  `src/__init__.py`, `last_token_refresh` within the last 50 minutes or since
  the last deploy
- logs contain `Tokens read from database`, `Socket Mode client:
  websocket-client`, `Bolt app is running`; **no** `Mounting volume`
- volume list: `fortnox_slack_bot-volume | None | Ready | /data` (detached)
  and `postgres-volume | Postgres | Ready | /var/lib/postgresql/data`
- `railway ssh --service production -- ls /data` → *No such file or directory*
- token row `updated_at` advances on each production deploy and every ~50 min;
  marker `done`; `advisory_locks_held: 0`

Staging answers the same health/deployment checks but is read-only: only
production's token row advances (`TOKEN_STORAGE_READONLY=true`).

Deploy notes:

- Every deploy rebuilds and does one startup token rotation, so deploys are
  safe but not free. Docs-only commits deploy too.
- A volume attach/detach creates its **own** replacement deployment. An
  immediate `railway redeploy` answers *"latest deployment … cannot be
  redeployed"*; wait for the volume deployment instead.
- After pushing `main`, the production deployment appears within seconds and
  moves `BUILDING → DEPLOYING → SUCCESS` (no volume: tens of seconds).

---

## 🔑 Key Implementation Details

### Token Management

#### **Multi-Environment Strategy (Production, Staging, Local)**

The bot uses **PostgreSQL for production/staging** and **file-based storage for local development**:

**Production (Railway main branch):**
- PostgreSQL database with read/write access
- Refreshes tokens every 50 minutes
- Saves updated tokens to database

**Staging (Railway staging branch):**
- Same PostgreSQL database (read-only via `TOKEN_STORAGE_READONLY=true`)
- Reads tokens from database (production manages refresh)
- Never refreshes tokens itself

**Local Development:**
- File-based storage (`fortnox_tokens.json`)
- **MUST use `TOKEN_STORAGE_READONLY=true` in `.env`**
- Sync tokens from production via: `./scripts/sync_tokens.sh`

#### **⚠️ CRITICAL: Fortnox OAuth Token Behavior**

**NEVER generate separate OAuth tokens for local development!**

Fortnox **only allows ONE active OAuth session per application**. When you generate new tokens (via `scripts/get_fortnox_token.py`), it **invalidates ALL previous refresh tokens**, including production's tokens.

**What happens if you generate new tokens locally:**
1. Run `./venv/bin/python scripts/get_fortnox_token.py` locally
2. ❌ **Production's refresh token is IMMEDIATELY INVALIDATED**
3. ❌ Production bot fails with "invalid_grant" error
4. ❌ Staging bot also fails (reads from same database)
5. 💥 **Entire system breaks until you regenerate tokens in production**

**Correct approach for local development:**
1. Set `TOKEN_STORAGE_READONLY=true` in local `.env`
2. Sync tokens from production: `./scripts/sync_tokens.sh`
3. Never run `get_fortnox_token.py` unless you're intentionally updating production

**Token Management Files:**
- `src/token_manager.py` - Handles reading/writing tokens with thread-safe locking
- `src/socket_watchdog.py` - Restarts the process in place when Socket Mode stays down (exit 42 fallback via `WATCHDOG_RESTART_MODE=exit`)
- `fortnox_tokens.json` - Stores current access_token and refresh_token locally (created automatically)
- `scripts/get_fortnox_token.py` - ⚠️ **PRODUCTION ONLY** - Generates initial tokens via OAuth flow
- `scripts/bootstrap_tokens.py` - One-shot seed/replace of stored tokens from env (`--replace` required for existing storage)
- `scripts/sync_tokens.sh` - Syncs tokens from production to a local mode-600 file (runs a read-only `psycopg2` query over `railway ssh`; never calls Fortnox)

**Env vars are a seed only.** `initialize_from_env()` writes them only when
storage is empty. There is no force-overwrite flag: restarting never replaces
live tokens (Fortnox rotates the refresh token on every refresh, so env
values go stale). Use `scripts/bootstrap_tokens.py --replace` when a dead
stored token must be replaced.

### Fortnox API Pagination
The `fortnox_client.py` implements automatic pagination:
- **Limit**: 500 articles per request (maximum allowed by API)
- **Method**: Uses `offset` parameter to fetch all pages
- **Total articles**: 519 (as of last test)
- **Articles in stock**: 139 (as of last test)

### Rate Limits
- **Fortnox API**: 300 requests/minute per access token
- **Current usage**: ~2 requests per full article fetch (well within limits)
- **Rate limit handling**: All commands and test scripts now handle rate limit errors gracefully
  - When rate limit is hit (HTTP 429), a `FortnoxRateLimitError` is raised
  - Processing stops immediately to prevent cascading failures
  - User-friendly message is displayed: "API rate limit exceeded, please wait a few minutes"
  - ⚠️ **IMPORTANT**: If you hit rate limits during testing, wait 3-5 minutes before retrying

### Fortnox request timeouts

`FortnoxClient._make_request()` passes `timeout=(connect, read)` on every
call: `FORTNOX_HTTP_CONNECT_TIMEOUT` (default 5s) and `FORTNOX_HTTP_TIMEOUT`
(default 20s). A timeout raises `FortnoxTimeoutError`, which the command
handlers turn into `⏱️ Fortnox svarade inte i tid` instead of a traceback. Do
not reuse the refresh budget: a slow refresh costs seconds, a false refresh
timeout can cost a manual re-authorization.

### Rotation marker

Production writes `fortnox_token_rotation.state='pending'` before calling the
token endpoint and flips it to `done` after `save_tokens()`. A marker still
pending at startup (older than the refresh budget) is reported with its
timestamp and host. Read-only staging never touches the table. A failed
marker write aborts the refresh (fail closed) and retries in minutes.

### Single-writer rotation (advisory lock)

Fortnox refresh tokens are single-use, and once the `/data` volume is gone
two deployments can overlap. Every production refresh therefore runs inside
`TokenManager.rotation_guard()`:

- `pg_try_advisory_lock(0x464F5254)` on a dedicated autocommit connection,
  polled for up to 10 s, released in `finally`. Session-level, so a killed
  holder is cleaned up by Postgres.
- After acquiring it, the row is re-read. If `updated_at` differs from the
  version this process last saw, the stored pair is **adopted** and Fortnox
  is not called (calling would spend an already-rotated token and answer
  `invalid_grant`).
- Postgres unreachable → fail closed (`RotationLockUnavailable`), no refresh.
- Read-only staging and local file storage never lock.

The marker still reports a crash between the request and the save; the lock
prevents two processes from both spending the token.

### Data Type Handling
- `QuantityInStock` may be returned as string or number - code handles both
- Always convert to float before comparison

---

## 🐛 Common Issues

### "invalid_grant" or "Invalid refresh token" error
**Cause**: Refresh token rotation - Fortnox issued a new refresh token that wasn't saved, or the env seed is stale
**Solution**:
1. Get a fresh pair: `./venv/bin/python scripts/get_fortnox_token.py`
2. Update `FORTNOX_*` in Railway (harmless: env never overwrites existing storage)
3. Replace the stored pair once:
   `python scripts/bootstrap_tokens.py --replace`
   (via a temporary Railway start command or `railway ssh`)
4. Restart the bot and check for "Access token refreshed successfully"

**Socket Mode wedge (bot alive but deaf):** `src/socket_watchdog.py`
re-executes the process after 180 s without a healthy session (fresh
interpreter, no container restart). Before v1.0.2 it exited 42 instead. If
the bot is not responding and logs show reconnect/`BrokenPipeError` loops,
check whether the `Re-executing …` line appears; if the process is gone,
`railway service restart` / `railway redeploy` as a manual fallback.
Since v1.0.4 the client is the `websocket-client` adapter (startup logs
`Socket Mode client: websocket-client`), which replaces the receive thread per
session; a blackhole that leaves the socket half-open is still only caught by
a restart, not by `is_connected()` (see ticket 022).

### "Command 'python' not found"
**Solution**: Use `./venv/bin/python` instead of `python`

### "Fortnox API rate limit exceeded (429)"
**Cause**: Too many API requests in a short period (>300 per minute)
**Solution**: 
1. Wait 3-5 minutes before making new requests
2. The bot automatically stops processing when rate limit is hit
3. All test scripts now handle this gracefully with clear error messages
4. **Prevention**: Avoid running multiple test scripts simultaneously

### "ModuleNotFoundError: No module named 'X'"
**Solution**: 
1. Ensure venv is activated or use `./venv/bin/python`
2. Check that module is in `requirements.txt`
3. Reinstall if needed: `./venv/bin/pip install -r requirements.txt`

### Bot not responding in Slack

**First check for a Socket Mode wedge**, not the tokens. The SDK can stay
"connected" in its own logs while every new session dies immediately:

```
Starting to receive messages from a new connection (session id: …)
on_error invoked (… error: BrokenPipeError, message: [Errno 32] Broken pipe)
… every 10 s
```

- `railway logs --service production --since 1h --filter "@level:error" > /tmp/log`
  then inspect the file: a steady ~347 lines/hour means a wedge, not a blip.
- `/healthz` (`railway ssh`, `python -c` + `urllib`) shows
  `"socket_connected": false` in that state.
- Fix for now: `railway service restart --service production --yes`
  (or `railway redeploy` if the CLI reports "Problem processing request").
  The process must be replaced; in-process reconnects will not recover.
- Root cause and the permanent fix: [tickets/021](tickets/021-socket-mode-wedge-root-cause.md).
- v1.0.1+ trips the watchdog and DMs the admin after 180 s. v1.0.2+
  re-executes the process in place, so the container stays up. Since v1.0.6
  production has no `/data` volume at all, so there is no mount to wait for.
  A stopped container means the fallback was used and the platform did not
  restart it; see "Restart policy must be `ALWAYS`" above.

Otherwise:

1. Check bot is running: `./venv/bin/python -m src.bot`
2. Verify Socket Mode is enabled in Slack App settings
3. Check `.env` file has all required tokens

### `railway ssh`: "No registered SSH keys found" or "Host key verification failed"
**Cause (keys)**: Railway has no SSH key for your account yet.
**Cause (host key)**: `ssh.railway.com` is not in `~/.ssh/known_hosts`, so
OpenSSH asks for confirmation; with no GUI it calls `ssh-askpass`, which is
usually not installed → `Host key verification failed`.

**Fix** (one-time, per machine):

```bash
# 1. Register a local key (use an unencrypted key, or have ssh-agent running)
railway ssh keys add -k ~/.ssh/id_ed25519.pub -n "$(hostname)"

# 2. Trust the Railway SSH host (its CLI does not ship the host key)
ssh-keyscan -t ed25519 ssh.railway.com >> ~/.ssh/known_hosts

# 3. Verify
railway ssh --service staging -- python -c "print('ssh-ok')"
```

Notes:
- `railway ssh` uses its own key scan; `-i/--identity-file` forces a specific
  private key if the wrong one is picked.
- `railway ssh keys list` shows what is registered; `railway ssh config
  --dry-run --service staging` prints the generated OpenSSH block
  (`HostName ssh.railway.com`, service-specific user).
- The interactive shell runs as **root** in the container while the bot runs
  as `botuser`. That is convenient for diagnostics but do not write token
  files as root from a staging shell.
- The container has **no `CAP_NET_ADMIN`**, so `iptables` cannot be used even
  as root. Railway does not expose `cap_add`/privileged mode. Do network-fault
  drills **locally** with `scripts/drill_watchdog.sh` (it runs the image with
  `--cap-add=NET_ADMIN` and installs iptables only inside that throwaway
  container). Keep iptables out of `deployment/Dockerfile`: the production
  image must not carry it.

---

## 📝 Code Style Guidelines

### Logging
- Use `logger.info()` for normal operations
- Use `logger.error()` for errors with stack traces
- Include context in log messages (e.g., counts, IDs)

### Error Handling
- Always handle API response data type variations
- Use try/except for type conversions
- Provide fallback values (e.g., `0` for missing quantities)

### API Calls
- Use pagination for list endpoints
- Log progress for long-running operations
- Respect rate limits (already well within bounds)

---

## 🚀 Recent Changes

### 2026-12-30: v1.0.6 production `/data` volume removed (ticket 024)
- Postgres was already authoritative; the volume only held a 4 KB mirror of
  the single token row and could hang a container start at
  `Mounting volume`. The production service now starts with no volume.
- `scripts/sync_tokens.sh` reads the row with a read-only `psycopg2` query
  over `railway ssh` and writes a mode-600 local file. It never calls Fortnox.
- `railway volume detach` **creates its own deployment** to replace the
  volume-mounting container. An immediate `railway redeploy` fails with
  *"latest deployment … cannot be redeployed"* — that is expected; wait for
  the detach deployment instead.
- Verified: `/data` absent, zero `Mounting volume` lines, rotation at
  10:07:11 (`last_refresh_ms=467`), marker `done`, `advisory_locks_held=0`,
  detach deploy `SUCCESS` in ~20 s (was 2–2.5 min with the handover).
- The volume object (`91bdb808-…`, detached) is kept for rollback; its file
  is stale (the 10:06 refresh token was spent at 10:07), so it is not a
  backup. Delete it deliberately after a couple of weeks.

### 2026-12-30: v1.0.5 single-writer rotation (ticket 027)
- **Advisory lock**: every refresh holds `pg_try_advisory_lock(0x464F5254)`
  on a dedicated session; after acquiring it the row is re-read and a pair
  rotated by another process is adopted instead of spending the refresh
  token again. Postgres down → fail closed.
- **Why now**: it is the prerequisite for removing the `/data` volume (024).
  The volume currently serialises deploys by accident; without it, Railway
  overlaps two deployments during a deploy.
- 132 unit tests; real-Postgres check with two connections confirmed the
  second `pg_try_advisory_lock` returns false.

### 2026-12-29: v1.0.4 Socket Mode over websocket-client (ticket 026)
- **Adapter swap**: `slack_bolt.adapter.socket_mode.websocket_client` with
  `websocket-client==1.9.2`. The SDK starts a fresh receive thread per
  session — the property PR #2269 gives the builtin client — so a stale
  OpenSSL error queue cannot poison later reconnects. The startup log prints
  `Socket Mode client: websocket-client`.
- The watchdog is unchanged (`client.is_connected()`), and all four drill
  cases pass: `sigterm`, `recover` (90 s cut), `exec`, `exit`.
- **Caveat**: a silent blackhole can leave the socket "connected"; use a TCP
  reset (as the drill now does) to exercise the client. This is recorded as a
  requirement for the phase 3 heartbeat.
- **Promoted early on 2026-12-30**: v1.0.3's builtin client wedged at 07:10
  and the volume blocked the replacement container, causing a 2 h 33 m
  outage. Staging on this adapter survived the same Slack disruption at
  07:12 in 0.47 s, so production was moved to v1.0.4 after ~26 h of soak
  instead of 72 h.

### 2026-12-29: v1.0.3 deploy-safe shutdown (ticket 025)
- **`setpriv` entrypoint**: Python is PID 1, so `SIGTERM` reaches it during
  a deploy (with `su` it never did).
- **`src/shutdown.py`**: SIGTERM sets the shutdown flag, stops new refreshes,
  waits up to 40 s for an in-flight rotation, then exits 0 (second signal:
  130). `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=45` on both services.
- **Re-exec hardening** (`src/process_restart.py`): `execv` with an absolute
  interpreter path, a 3-per-30-minutes budget that falls back to exit 42, and
  the health server is closed before the exec.
- **Drill**: new `MODE=sigterm` (no live Slack session needed).

### 2026-12-22: v1.0.1 hardening (tickets 005–019)
- **Reconnect backoff** (`src/reconnect_backoff.py`): 5s → 60s with ±20%
  jitter; resets after a session stays up for 5 minutes.
- **Refresh timing** (`src/refresh_metrics.py`): request/save/total ms, a
  warning at 25% of the 45s budget, and the last/max values in `/healthz`
  and `/bot status`.
- **Request timeouts** (`src/fortnox_client.py`): bounded connect/read on
  every Fortnox data call, with `FortnoxTimeoutError` surfaced to the user.
- **Rotation marker** (`src/token_manager.py`): `pending` before the refresh,
  `done` after the save; a stale marker is reported at startup.
- **Bounded startup refresh** (`src/startup_refresh.py`): one admin alert,
  retries at 30s/60s/120s, no retry on `invalid_grant`, then exit non-zero
  instead of sleeping an hour.
- **`/healthz`** (`src/health.py`): JSON status on `$PORT`; 200 connected,
  503 degraded. Railway's healthcheck uses it on both services (see
  "Restart policy must be `ALWAYS`").
- **Read-only token reload** (`src/token_reload.py`): staging re-reads the
  access token from storage on a 60s TTL and once after a 401. Never
  refreshes or writes.
- **Read-only DB role**: `scripts/create_readonly_db_role.py` creates
  `staging_ro`; `_init_database()` skips DDL in read-only mode.
- **Token logging**: only last-4 tails; the OAuth helper no longer prints or
  dumps secrets.
- **Unit tests**: `./venv/bin/python -m unittest discover -s tests/unit`.

### 2026-12-21: Socket Mode watchdog & safe token seeding
- **Socket Mode watchdog** (`src/socket_watchdog.py`): exits the process
  (code 42) after 180s without a healthy session. Fixes the bolt-python
  #1669 reconnect loop where the SDK never returns from `handler.start()`
  and the bot stays alive but deaf until manually restarted. Sends an admin
  alert before exiting.
- **Dependency upgrade**: `slack-bolt==1.31.2`, `slack_sdk==3.52.0`
  (includes upstream Socket Mode reconnect fixes).
- **Removed `FORCE_TOKEN_FROM_ENV`**: env tokens are now a first-run seed
  only. A restart can no longer overwrite live tokens with stale values.
- **`scripts/bootstrap_tokens.py`**: explicit one-shot replace path
  (`--replace`), validates via a real refresh before writing.

### 2025-10-25: Token Rotation Fix (Critical)
- **Fixed refresh token rotation bug**: Bot now properly handles Fortnox token rotation
  - Fortnox issues NEW refresh tokens when refreshing (OAuth best practice)
  - Previous code only saved access token, causing old refresh token to become invalid
  - Now uses persistent file storage (`fortnox_tokens.json`) that survives restarts
  - Both access AND refresh tokens are saved on every refresh
  - **Migration**: Token file auto-initializes from environment variables on first run
  - This fixes the "invalid_grant" error that stopped the bot after ~50 minutes

### 2025-10-24: Rate Limit Protection & Price Lists
- **Rate limit handling**: Added `FortnoxRateLimitError` exception
  - All Slack commands now stop immediately on rate limit (HTTP 429)
  - All test scripts gracefully handle rate limits with clear messages
  - Prevents cascading failures that could ban access tokens
- **HoReCa price list integration**:
  - Dynamic lookup of HoReCa price list at startup
  - Beer keg prices now fetched from price list B (HoReCa)
  - Fallback to `SalesPrice` if price list entry not found
- **Token refresh automation**: Built into app startup and runs every 50 minutes

### 2025-10-21: Pagination Implementation
- Implemented automatic pagination in `get_articles()`
- Now retrieves all 519 articles instead of just first page (~43 articles)
- Fixed data type conversion bug for `QuantityInStock`
- Added detailed logging for pagination progress

---

## 📚 External Documentation

- [Slack Bolt Python](https://slack.dev/bolt-python/)
- [Fortnox API Documentation](https://developer.fortnox.se/)
- [Fortnox API Reference](https://apps.fortnox.se/apidocs/)

---

## 💡 Tips for Agents

1. **Always test changes**: Run `./venv/bin/python test_fortnox.py` after modifying API client
2. **Check logs**: Bot logs contain useful debugging information
3. **Environment variables**: Sensitive data is in `.env` (not committed to git)
4. **Pagination**: Remember that Fortnox API has limits - always implement pagination for lists
5. **Rate limits**: 
   - 300 requests/minute limit enforced by Fortnox
   - All code includes `FortnoxRateLimitError` handling
   - Testing multiple price lists can quickly hit the limit
   - **Best practice**: Test with small datasets first, then scale up
6. **Error handling**: Always catch `FortnoxRateLimitError` separately from generic exceptions

---

**Last Updated**: 2026-12-30
