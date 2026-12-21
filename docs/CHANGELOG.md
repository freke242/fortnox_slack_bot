# Changelog

All notable changes to the Fortnox Slack Bot will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Socket Mode watchdog (`src/socket_watchdog.py`): exits the process after
  180s without a healthy session so Railway restarts a clean container, and
  sends an admin alert first. Fixes the bolt-python #1669 reconnect loop
  (bot alive but deaf, `BrokenPipeError` on every reconnect).
- `scripts/bootstrap_tokens.py`: explicit one-shot seed/replace of stored
  tokens from environment variables. Refuses to overwrite existing storage
  without `--replace`, validates the env refresh token with Fortnox before
  writing, and supports `--dry-run`.
- Unit-testable watchdog module (poll/threshold/exit logic) with no Slack
  imports.

### Changed
- `slack-bolt` 1.18.1 → 1.31.2, `slack_sdk` 3.36.0 → 3.52.0 (upstream Socket
  Mode reconnect fixes).
- `psycopg2-binary` 2.9.9 → 2.9.11 (wheel support on newer Python).
- `initialize_from_env()` now inspects durable storage only, so an empty
  database/volume is seeded even when env fallback tokens exist.

### Removed
- `FORCE_TOKEN_FROM_ENV`: env tokens are a first-run seed only. A restart
  can no longer overwrite live tokens with stale values (which would burn
  the rotated refresh token).

### Fixed
- Restart-time token overwrite risk (would have replaced the fresh DB token
  with the Sep 8 env snapshot during the 2026-12-21 recovery).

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
