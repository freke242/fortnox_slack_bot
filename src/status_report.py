"""
Human-readable status text for the ``/bot status`` command.

Kept dependency-free (no Slack, no Fortnox, no DB) so the formatting can be
unit tested without credentials or network. The caller passes the health
snapshot plus a few environment facts; nothing here reads the environment
itself except through those arguments.
"""
from datetime import datetime, timezone

from src.refresh_metrics import format_ms


def _utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def format_uptime(seconds):
    """Render an uptime in seconds as a short human string."""
    seconds = max(0, int(seconds or 0))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def format_timestamp(value, never="aldrig"):
    """Render an ISO-8601 UTC timestamp compactly; ``None`` -> *never*."""
    if not value:
        return never
    text = str(value).strip().replace("+00:00", "Z").replace("T", " ")
    # Fortnox/DB timestamps carry microseconds; they add noise here.
    if "." in text:
        head, _, tail = text.partition(".")
        text = head + ("Z" if tail.endswith("Z") else "")
    return text


def format_refresh_duration(snapshot):
    """
    Render the measured refresh duration, or ``None`` before the first one.

    The worst value is only shown when it is larger than the last one; a
    single sample does not need to be repeated.
    """
    last = (snapshot or {}).get("last_refresh_ms")
    if last is None:
        return None
    text = format_ms(last)
    worst = (snapshot or {}).get("max_refresh_ms")
    if worst is not None and worst > last:
        text += f", max {format_ms(worst)}"
    return text


def format_status(
    snapshot,
    *,
    version=None,
    environment=None,
    branch=None,
    commit=None,
    storage_mode=None,
    storage_backend=None,
    admin_target=None,
    refresh_interval_minutes=None,
    now=None,
):
    """
    Build the ``/bot status`` message.

    ``snapshot`` is the dict from ``HealthState.snapshot()``. Everything else
    is optional context; unknown values are simply left out.
    """
    snapshot = snapshot or {}
    connected = bool(snapshot.get("socket_connected"))
    icon = "🟢" if connected else "🔴"
    state = "ansluten" if connected else "FRÅNKOPPLAD"

    lines = [f"{icon} *fortnox_bot* — {state}"]

    where = []
    if version:
        where.append(f"v{version}")
    if environment:
        where.append(f"miljö `{environment}`")
    if branch:
        where.append(f"gren `{branch}`")
    if commit:
        where.append(f"commit `{str(commit)[:7]}`")
    if where:
        lines.append("• " + " · ".join(where))

    since = format_timestamp(snapshot.get("last_session_established"))
    if connected:
        lines.append(f"• Socket Mode: ansluten sedan {since}")
    else:
        lines.append(f"• Socket Mode: **nere** (senaste session {since})")

    lines.append(f"• Uptime: {format_uptime(snapshot.get('uptime_seconds'))}")

    storage = []
    if storage_mode:
        storage.append(storage_mode)
    if storage_backend:
        storage.append(storage_backend)
    if storage:
        storage_text = " · ".join(storage)
        last_read = format_timestamp(snapshot.get("last_token_reload"))
        if last_read != "aldrig":
            storage_text += f" — senast läst {last_read}"
        lines.append(f"• Tokenlagring: {storage_text}")

    if refresh_interval_minutes:
        last_refresh = format_timestamp(snapshot.get("last_token_refresh"))
        duration = format_refresh_duration(snapshot)
        if duration:
            last_refresh = f"{last_refresh} ({duration})"
        lines.append(
            f"• Tokenförnyelse: var {refresh_interval_minutes}:e minut "
            f"— senast {last_refresh}"
        )
    else:
        lines.append(
            "• Tokenförnyelse: avstängd (produktionen äger rotationen)"
        )

    if admin_target:
        lines.append(f"• Adminlarm: `{admin_target}`")
    else:
        lines.append("• Adminlarm: ⚠️ inte konfigurerat")

    lines.append(f"• Kontrollerad: {format_timestamp(now or _utc_now_iso())}")
    return "\n".join(lines)
