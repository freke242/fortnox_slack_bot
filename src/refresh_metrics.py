"""
Pure helpers for timing and judging a Fortnox token refresh.

A refresh is one HTTP call plus one storage write. Fortnox rotates the
refresh token server-side when the call succeeds, so the risky interval is
"response received -> token persisted", not the HTTP duration alone. Keeping
the arithmetic and the log wording here (no Slack, no Fortnox, no DB) makes
the thresholds unit testable.
"""

#: The single source of truth for how long a refresh may take. Used by the
#: HTTP call in ``src/bot.py`` and quoted in every log line and /healthz.
DEFAULT_REFRESH_TIMEOUT_SECONDS = 45

#: Warn at a quarter of the budget, long before a real timeout is a risk.
WARN_FRACTION = 0.25

#: A single-row write should not take seconds; it signals a struggling DB.
SAVE_WARN_MS = 2000


def percentage_of_budget(duration_ms, timeout_seconds=DEFAULT_REFRESH_TIMEOUT_SECONDS):
    """Share of the timeout budget a refresh used, as a percentage."""
    budget_ms = float(timeout_seconds) * 1000.0
    if budget_ms <= 0:
        return 0.0
    return max(0.0, float(duration_ms or 0) / budget_ms * 100.0)


def is_slow(duration_ms, timeout_seconds=DEFAULT_REFRESH_TIMEOUT_SECONDS,
            fraction=WARN_FRACTION):
    """True when a refresh used at least ``fraction`` of the budget."""
    return percentage_of_budget(duration_ms, timeout_seconds) >= fraction * 100.0


def is_slow_save(save_ms, threshold_ms=SAVE_WARN_MS):
    """True when persisting the rotated pair took suspiciously long."""
    return float(save_ms or 0) >= float(threshold_ms)


def format_ms(value):
    """Render a duration compactly: ``218 ms`` / ``1.2 s`` / ``1 min 5 s``."""
    ms = max(0.0, float(value or 0))
    if ms < 1000:
        return f"{int(round(ms))} ms"
    seconds = ms / 1000.0
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rem = divmod(int(seconds), 60)
    return f"{minutes} min {rem} s"


def success_line(request_ms, total_ms, save_ms,
                 timeout_seconds=DEFAULT_REFRESH_TIMEOUT_SECONDS):
    """One line per successful refresh, always logged."""
    pct = percentage_of_budget(total_ms, timeout_seconds)
    return (
        f"⏱️ Fortnox refresh ok in {int(request_ms)} ms "
        f"({pct:.1f}% of the {int(timeout_seconds * 1000)} ms budget), "
        f"saved in {int(save_ms)} ms (total {int(total_ms)} ms)"
    )


def slow_line(total_ms, timeout_seconds=DEFAULT_REFRESH_TIMEOUT_SECONDS):
    """Warning text for a refresh that used a quarter of the budget or more."""
    pct = percentage_of_budget(total_ms, timeout_seconds)
    return (
        f"⚠️  Fortnox refresh slow: {int(total_ms)} ms "
        f"({pct:.0f}% of the {int(timeout_seconds * 1000)} ms budget)"
    )


def slow_save_line(save_ms, backend="storage"):
    """Warning text for a slow persistence of the rotated pair."""
    return (
        f"⚠️  Saving rotated Fortnox tokens took {int(save_ms)} ms "
        f"({backend}) - the grant is only safe once this write completes"
    )
