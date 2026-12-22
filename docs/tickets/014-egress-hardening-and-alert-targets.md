# 014 — Egress hardening evaluation and alert-target hardening

**Status:** Done
**Priority:** P2
**Branch:** `stability_fixes`
**Files:** `scripts/drill_watchdog.sh`, `src/bot.py` (`_post_admin_alert`),
`docs/RAILWAY_DEPLOYMENT.md`, `docs/AGENTS.md`
**Depends on:** [011](011-release-v1-0-1.md)

## Part A — can we firewall the container? (evaluation, no code)

**Question:** should the bot image ship `iptables` rules that restrict
outbound traffic?

**Answer: no, and it cannot work on Railway today.**

- `iptables -A OUTPUT …` needs `CAP_NET_ADMIN`. The Railway container has
  `CapEff=0x800405fb` — no NET_ADMIN, NET_RAW or PTRACE — and Railway does
  not expose `cap_add` or privileged mode (open feature requests on their
  feedback board ask for exactly this). Even as root inside the container the
  rule fails with `Permission denied (you must be root)`.
- Shipping `iptables` in `deployment/Dockerfile` would only add a root-only
  binary that always fails, plus image weight. It has been removed from the
  staging container and must stay out of the image.
- Even with NET_ADMIN the value is limited for this app:
  - rules match **IPs**, but `slack.com` / `apps.fortnox.se` sit behind
    rotating CDN addresses — an allowlist would randomly break reconnects and
    Fortnox calls, the exact failure mode we are fixing;
  - DNS and Railway private networking (`postgres.railway.internal`) must stay
    open, so the ruleset needs careful ordering;
  - the process already holds DB credentials and all tokens in memory, so
    allowing 443 *anywhere* still permits exfiltration. Real egress control
    belongs at a proxy/NAT gateway in front of the service, not in the pod.
- Hardening we **do** keep instead: non-root `botuser`, read-only DB role for
  staging ([013](013-staging-readonly-db-role.md)), minimal Slack scopes,
  pinned dependencies, `/healthz` plus `ON_FAILURE` restart policy.

The network-fault part of the watchdog drill therefore runs **locally** with
`--cap-add=NET_ADMIN` via `scripts/drill_watchdog.sh`.

## Part B — alert targets must be addressable

The watchdog drill surfaced a real, latent bug in the alert path: the
configured value was `D09NUKU1L8L`, the ID Slack shows when you click **your
own avatar**. That is the self-DM ("You") channel — structurally a DM, so it
has a `D…` id, but no bot can post into it. The drill logged
`channel_not_found` at the moment the watchdog fired, i.e. the alert would
have been lost in a real incident.

Rules now documented and enforced:

- [x] A `U…` member ID works with `chat:write` alone — Slack creates the DM.
      Verified 2026-12-22 for both services (production → `D09JCTXTFLZ`,
      staging → `D09P44XTBJM`).
- [x] A `C…`/`G…` channel ID works if the bot is a member; visibility is then
      everyone in the channel. DM = one person only.
- [x] A `D…` id is only valid when it is the DM between *this* app and that
      user; ids from another app/workspace or the self-DM never work.
- [x] `_post_admin_alert()` now logs an actionable hint on
      `channel_not_found` (use `U…` or a channel the bot is in) instead of
      only the raw Slack error.
- [x] `docs/RAILWAY_DEPLOYMENT.md` → "Admin alerts" section with the current
      values, the visibility table and the self-DM trap.
- [x] `scripts/drill_watchdog.sh` header documents the same rule.
- [x] Set `SLACK_ADMIN_CHANNEL_ID=U09NMKF60CD` on `staging`
      (deployment `5d50f5d2-2c09-4326-b69b-c5a87f2a3d9c`, SUCCESS 2026-12-22
      10:28 CET; `/healthz` → `ok`, socket connected).

## Verification

| Check | Result |
|---|---|
| `iptables` inside Railway container | fails: no `CAP_NET_ADMIN`, no `cap_add` support |
| `iptables` in a local `--cap-add NET_ADMIN` container | works (`iptables v1.8.11`) |
| Production alert DM | delivered 2026-12-22 (`D09JCTXTFLZ`) |
| Staging alert DM | delivered 2026-12-22 (`D09P44XTBJM`) |
| Drill alert with a `D…` self-DM id | `channel_not_found` — now self-explanatory in the log |

## Follow-ups (not blocking v1.0.1)

- Point the Railway healthcheck path at `/healthz` (turn the health monitor
  into a platform-level restart trigger).
- Delete the leftover `FORCE_TOKEN_FROM_ENV` variable in production; the code
  ignores it since [003](003-remove-force-token-from-env.md).
- Revisit egress filtering only if Railway ships `cap_add`, and then evaluate
  an egress proxy rather than in-container rules.
