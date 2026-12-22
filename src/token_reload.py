"""
Read-only access-token reloading for staging.

Staging runs with ``TOKEN_STORAGE_READONLY=true`` and must never refresh or
write tokens (production owns rotation). But the access token captured at
startup expires after ~1 hour, so staging commands start failing with 401
until the service is restarted.

This helper re-reads the access token from durable storage on a short TTL and
force-reloads once after a 401. It never calls the Fortnox token endpoint and
never writes anything. Production never uses this path.

Kept free of Slack/Fortnox imports so it can be unit tested.
"""
import logging
import time

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 60


def _tail(token):
    if not token:
        return "none"
    return f"...{token[-4:]}"


class ReadOnlyTokenReloader:
    """Reloads the access token from storage in read-only mode."""

    def __init__(
        self,
        token_manager,
        apply_token,
        *,
        current_token=None,
        ttl_seconds=DEFAULT_TTL_SECONDS,
        clock=None,
    ):
        """
        Args:
            token_manager: object exposing ``readonly`` and
                ``load_stored_tokens()``.
            apply_token: callable(token) that pushes the token into the client.
            current_token: token already in use, to avoid a redundant apply.
            ttl_seconds: minimum seconds between storage reads.
            clock: injectable monotonic clock (tests).
        """
        self._token_manager = token_manager
        self._apply_token = apply_token
        self._current_token = current_token
        self._ttl = ttl_seconds
        self._clock = clock or time.monotonic
        self._last_check = None

    @property
    def enabled(self):
        return bool(getattr(self._token_manager, "readonly", False))

    def _reload(self):
        tokens = self._token_manager.load_stored_tokens()
        if not tokens or not tokens.get("access_token"):
            logger.warning(
                "Read-only token reload: no tokens found in storage"
            )
            return False

        token = tokens["access_token"]
        if token == self._current_token:
            return False

        self._current_token = token
        self._apply_token(token)
        logger.info(f"♻️  Reloaded Fortnox access token from storage ({_tail(token)})")
        return True

    def ensure_fresh(self, force=False):
        """
        Reload when the TTL expired (or when ``force`` is set).

        Returns True if a new token was applied.
        """
        if not self.enabled:
            return False

        now = self._clock()
        if (
            not force
            and self._last_check is not None
            and (now - self._last_check) < self._ttl
        ):
            return False

        self._last_check = now
        return self._reload()

    def force_reload(self):
        """Reload immediately, bypassing the TTL (used after a 401)."""
        return self.ensure_fresh(force=True)
