"""
Socket Mode watchdog.

The Slack SDK's built-in Socket Mode client can get stuck after a
BrokenPipeError (see slackapi/bolt-python#1669): every reconnect fails
instantly and ``handler.start()`` never returns, so the process stays alive
but never receives Slack events again. Only a fresh process cures it.

This module contains the decision logic and the polling loop, kept free of
Slack imports so it can be unit tested.
"""
import logging
import os
import time

logger = logging.getLogger(__name__)

# Tuning knobs (module level so tests and operators can override them)
POLL_SECONDS = 15
TIMEOUT_SECONDS = 180
EXIT_CODE = 42


def is_expired(disconnected_since, now, threshold=TIMEOUT_SECONDS):
    """True when the socket has been down continuously for the threshold."""
    return disconnected_since is not None and (now - disconnected_since) >= threshold


def run_watchdog(
    get_connected,
    on_stuck,
    stop_event,
    *,
    poll_seconds=POLL_SECONDS,
    threshold=TIMEOUT_SECONDS,
    exit_code=EXIT_CODE,
    clock=time.monotonic,
    exit_func=os._exit,
):
    """
    Poll the socket and hard-exit when it has been down for ``threshold``.

    Args:
        get_connected: callable returning bool; must not raise (or exceptions
            are treated as "not connected").
        on_stuck: callable(down_for_seconds) invoked once before exiting.
        stop_event: threading.Event; loop ends when set.
        poll_seconds: seconds between checks.
        threshold: seconds of continuous downtime before exiting.
        exit_code: process exit code.
        clock: injectable monotonic clock (tests).
        exit_func: injectable exit function (tests).
    """
    disconnected_since = None
    last_log_at = 0.0

    while not stop_event.wait(poll_seconds):
        try:
            connected = bool(get_connected())
        except Exception as e:  # never let the watchdog die from a probe error
            logger.debug(f"Watchdog: connection probe failed: {e}")
            connected = False

        now = clock()

        if connected:
            if disconnected_since is not None:
                logger.info(
                    "✅ Socket Mode session restored after "
                    f"{int(now - disconnected_since)}s"
                )
            disconnected_since = None
            continue

        if disconnected_since is None:
            disconnected_since = now
            logger.warning("⚠️  Socket Mode session is down - watchdog timer started")

        down_for = now - disconnected_since

        if is_expired(disconnected_since, now, threshold):
            logger.critical(
                f"🚨 Socket Mode has been down for {int(down_for)}s "
                f"(threshold {int(threshold)}s). "
                "Exiting for a clean container restart..."
            )
            try:
                on_stuck(down_for)
            except Exception as e:
                logger.error(f"Watchdog: on_stuck callback failed: {e}")
            exit_func(exit_code)
            return

        if down_for - last_log_at >= 60:
            logger.warning(
                f"⚠️  Socket Mode still down after {int(down_for)}s "
                f"(restart at {int(threshold)}s)"
            )
            last_log_at = down_for
