"""
Reconnect backoff for Socket Mode handler restarts.

The SDK handles its own socket reconnects; this backoff governs the outer
loop that re-creates the handler after ``handler.start()`` returns or raises.
A fixed short sleep produces a tight retry storm during an outage, so use
exponential backoff with jitter and reset it after a stable session.

Kept free of Slack imports so it can be unit tested.
"""
import random

BASE_DELAY_SECONDS = 5
MAX_DELAY_SECONDS = 60
JITTER_FRACTION = 0.2
STABLE_SESSION_SECONDS = 300


def next_reconnect_delay(
    attempt,
    rng=None,
    *,
    base=BASE_DELAY_SECONDS,
    cap=MAX_DELAY_SECONDS,
    jitter=JITTER_FRACTION,
):
    """
    Delay before retry number ``attempt`` (1-based): 5s, 10s, 20s, 40s, 60s...

    Jitter is applied as a +/- fraction of the base delay, then the result is
    clamped to ``cap`` so no retry ever waits longer than a minute.
    """
    rng = rng or random
    attempt = max(1, int(attempt))
    raw = min(base * (2 ** (attempt - 1)), cap)
    factor = 1.0 + rng.uniform(-jitter, jitter)
    return max(0.0, min(raw * factor, cap))


class ReconnectBackoff:
    """Tracks consecutive failures and produces the next retry delay."""

    def __init__(
        self,
        *,
        base=BASE_DELAY_SECONDS,
        cap=MAX_DELAY_SECONDS,
        jitter=JITTER_FRACTION,
        stable_session=STABLE_SESSION_SECONDS,
        rng=None,
    ):
        self.base = base
        self.cap = cap
        self.jitter = jitter
        self.stable_session = stable_session
        self.rng = rng
        self._attempt = 0

    @property
    def attempt(self):
        """Number of consecutive failed/short sessions since the last reset."""
        return self._attempt

    def reset(self):
        self._attempt = 0

    def next_delay(self):
        """Advance the attempt counter and return the delay before retrying."""
        self._attempt += 1
        return next_reconnect_delay(
            self._attempt,
            self.rng,
            base=self.base,
            cap=self.cap,
            jitter=self.jitter,
        )

    def record_session(self, seconds):
        """
        Account for a session that just ended.

        Returns True when the session ran long enough to count as stable (the
        backoff was reset), False otherwise.
        """
        if seconds >= self.stable_session:
            self.reset()
            return True
        return False
