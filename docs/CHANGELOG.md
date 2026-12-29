# Changelog

All notable changes to the Fortnox Slack Bot will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.2] - 2026-12-29

### Changed
- The Socket Mode watchdog now **re-executes the process in place**
  (`os.execvp` from the original command line) instead of exiting 42 for a
  container restart. A fresh interpreter is all the stale-OpenSSL wedge needs,
  and it removes the dependency on Railway restarting the container — which
  failed twice in a week (exhausted `ON_FAILURE` budget on staging; a hung
  `/data` volume attach on production left the deployment `CRASHED` and
  stopped for 3 h 24 min even with `restartPolicyType: ALWAYS`).
- `exit 42` remains the fallback if the re-exec itself fails, and
  `WATCHDOG_RESTART_MODE=exit` restores the old behaviour for the drill.
- The watchdog waits up to 30 s for an in-flight Fortnox token refresh to
  finish before restarting, so a rotation is never killed mid-flight.

### Added
- `SOCKET_WATCHDOG_THRESHOLD_SECONDS` (default 180, minimum 5) so the local
  NET_ADMIN drill can exercise the watchdog in ~40 s.

## [1.0.1] - 2026-12-28

### Added
- Socket Mode watchdog (`src/socket_watchdog.py`): exits the process after
  180s without a healthy session so Railway restarts a clean container, and
  sends an admin alert first. Fixes the bolt-python #1669 reconnect loop
  (bot alive but deaf, `BrokenPipeError` on every reconnect).
- `/healthz` endpoint (`src/health.py`): JSON status on `$PORT` (200 while the
  socket is connected, 503 otherwise) for external monitoring and an optional
  Railway health check.
- Exponential backoff with jitter for handler restarts (5s → 60s, reset after
  a session stays up for 5 minutes).
- Bounded startup token-refresh retries (30s/60s/120s) with a single admin
  alert and a fast non-zero exit instead of sleeping for an hour.
- Read-only access-token reload for staging (`src/token_reload.py`): re-reads
  the token from durable storage on a 60s TTL and once after a 401. Never
  refreshes or writes.
- `scripts/bootstrap_tokens.py`: explicit one-shot seed/replace of stored
  tokens from environment variables. Refuses to overwrite existing storage
  without `--replace`, validates the env refresh token with Fortnox before
  writing, and supports `--dry-run`.
- `scripts/create_readonly_db_role.py`: creates the `staging_ro` Postgres
  role with read-only grants so staging cannot write tokens even if the
  application guard is bypassed.
- Unit tests for the watchdog, backoff, startup retries, health endpoint and
  token reloader (`tests/unit/`, stdlib `unittest`, no network).
- Refresh latency instrumentation (`src/refresh_metrics.py`): every successful
  refresh logs request/save/total milliseconds and the share of the 45 s
  budget, warns at 25 % of the budget (and at a 2 s storage write), and
  exposes `last_refresh_ms`, `max_refresh_ms`, `last_save_ms` and
  `refresh_timeout_ms` via `/healthz` and `/bot status`.
- Bounded timeouts on every Fortnox data request (`FORTNOX_HTTP_TIMEOUT`,
  default 20 s; `FORTNOX_HTTP_CONNECT_TIMEOUT`, default 5 s) with a
  `FortnoxTimeoutError` and a friendly Swedish reply instead of a traceback.
- Crash-safe rotation marker (`fortnox_token_rotation`): a `pending` row is
  written before each refresh and flipped to `done` after the rotated pair is
  persisted. A marker left pending past the refresh budget is reported at
  startup with its timestamp and host, so a lost rotation is no longer a
  silent `invalid_grant` up to 50 minutes later.

### Changed
- Railway restart policy is now `ALWAYS` for both services (was `ON_FAILURE`
  with max 3 restarts on staging and 10 on production). A watchdog exit
  always gets a fresh container instead of leaving the service stopped, as
  happened on 2026-12-28 when staging had used up its 3 restarts.
- Railway healthcheck is now the HTTP check `/healthz` on both services, so a
  wedged (deaf but alive) process also fails the platform's own check.
- `slack-bolt` 1.18.1 → 1.31.2, `slack_sdk` 3.36.0 → 3.52.0 (upstream Socket
  Mode reconnect fixes).
- `psycopg2-binary` 2.9.9 → 2.9.11 (wheel support on newer Python).
- `initialize_from_env()` now inspects durable storage only, so an empty
  database/volume is seeded even when env fallback tokens exist.
- Read-only token storage skips the `CREATE TABLE` DDL at startup (a
  read-only role has no `CREATE` on the schema).
- Token refresh logs print the token tail (last 4 chars) instead of a prefix.

### Removed
- `FORCE_TOKEN_FROM_ENV`: env tokens are a first-run seed only. A restart
  can no longer overwrite live tokens with stale values (which would burn
  the rotated refresh token).
- `time.sleep(3600)` in the startup failure path: the container now exits
  non-zero so the platform restarts it.
- Token/secret prefixes from the OAuth helper output and the
  `debug_curl_command.sh` dump (it contained the encoded client secret).

### Fixed
- Restart-time token overwrite risk (would have replaced the fresh DB token
  with the Sep 8 env snapshot during the 2026-12-21 recovery).
- Staging's Fortnox commands failing with 401 roughly an hour after startup
  because the access token was captured once and never reloaded.

## [1.0.0] - 2025-09-30

### Added
- Initial release of Fortnox Slack Bot
- Slack bot integration using Socket Mode
- Fortnox API client implementation
- `/fortnox-stock` command to list all articles in stock
- `/fortnox-stock [minimum]` command to filter by minimum quantity
- `/fortnox-article <number>` command to get article details
- Bot mention handler for help information
- Comprehensive documentation (README, QUICKSTART, DEPLOYMENT)
- Configuration validation script
- Test script for Fortnox API connection
- Docker support with Dockerfile and docker-compose.yml
- Systemd service file for Linux deployment
- Setup script for easy installation
- Environment variable configuration with .env.example
- Logging configuration for debugging

### Features
- 📦 Real-time inventory tracking
- 🔍 Article search by number
- 📊 Stock filtering by quantity
- 💬 Interactive Slack responses
- 🔐 Secure credential management
- 🐳 Docker deployment support
- 🔄 Auto-restart on failure (systemd)
- 📝 Comprehensive error handling
- 🎨 Formatted table output for stock lists

### Security
- Environment-based credential management
- No hardcoded secrets
- Secure token handling
- Non-root Docker user
- Private temp directory in systemd

### Documentation
- Complete README with setup instructions
- Quick start guide for 5-minute setup
- Deployment guide covering multiple platforms
- API reference documentation
- Troubleshooting guide
- Contributing guidelines

## [Unreleased]

### Planned Features
- Stock level alerts and notifications
- Low stock warnings
- Create and update articles via Slack
- Stock movement history
- Search by multiple criteria (EAN, supplier, etc.)
- Article image display in Slack
- Export data to CSV
- Automated inventory reports
- Scheduled stock reports
- Interactive buttons for common actions
- Multi-language support
- Custom stock location filtering
- Integration with other warehouse systems

### Ideas for Future Releases
- Web dashboard for configuration
- Analytics and reporting
- Stock forecasting
- Barcode scanning integration
- Mobile app notifications
- Integration with shopping carts
- Supplier order automation
- Price tracking and alerts

## Contributing

See [README.md](README.md) for contribution guidelines.

## Support

For issues and questions:
- Check the documentation first
- Search existing issues
- Create a new issue with detailed information
- Include logs and error messages

## License

See [LICENSE](LICENSE) file for details.
