"""
Bounded retries for the startup Fortnox token refresh.

A failed startup refresh used to leave the container alive but idle for an
hour, which Railway sees as healthy. Instead: alert once, retry a couple of
times with backoff, then fail fast so Railway restarts the container.
"""
import logging

DEFAULT_RETRY_DELAYS = (30, 60, 120)


def attempt_startup_refresh(
    refresh,
    *,
    token_dead,
    alert,
    sleep,
    log=None,
    delays=DEFAULT_RETRY_DELAYS,
):
    """
    Run ``refresh()`` once and retry transient failures.

    Args:
        refresh: callable returning True on success, False on a transient
            failure, or ``token_dead`` for a permanent 4xx/invalid_grant.
        token_dead: sentinel object used by ``refresh`` for permanent errors.
        alert: callable invoked exactly once, on the first failure.
        sleep: callable used to wait between attempts (injectable for tests).
        log: logger (defaults to this module's logger).
        delays: delays between retries in seconds.

    Returns:
        True when a refresh eventually succeeded, False when the token is
        dead or all attempts were exhausted.
    """
    log = log or logging.getLogger(__name__)

    result = refresh()
    if result is True:
        return True

    alert()

    if result is token_dead:
        log.error(
            "Startup token refresh failed permanently (4xx/invalid_grant) - "
            "not retrying; the stored grant requires re-authorization"
        )
        return False

    total_attempts = len(delays) + 1
    for attempt, delay in enumerate(delays, start=1):
        log.warning(
            f"Startup token refresh failed "
            f"(attempt {attempt}/{total_attempts}); retrying in {delay}s"
        )
        sleep(delay)
        result = refresh()
        if result is True:
            log.info(f"Startup token refresh succeeded on attempt {attempt + 1}")
            return True
        if result is token_dead:
            log.error(
                "Startup token refresh failed permanently (4xx/invalid_grant) - "
                "not retrying; the stored grant requires re-authorization"
            )
            return False

    log.error(
        f"Startup token refresh failed after {total_attempts} attempts - "
        "exiting so the platform restarts the container"
    )
    return False
