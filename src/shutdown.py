"""
Deploy-safe shutdown (ticket 025).

Railway sends ``SIGTERM`` to PID 1 and then ``SIGKILL`` after
``RAILWAY_DEPLOYMENT_DRAINING_SECONDS`` (default **0**). A token refresh in
flight at that moment can be killed after Fortnox rotated the refresh token
but before the new pair was persisted, which loses the grant.

This module makes ``SIGTERM`` wait for the in-flight refresh before exiting.
It is deliberately free of Slack imports and takes its "busy" probe, clock and
exit function as arguments so the behaviour is unit tested without a network
or a real signal.

The probe is a predicate rather than the refresh lock itself: a ``SIGTERM``
during the *startup* refresh is handled by the same thread that holds the
lock, and trying to acquire it there would deadlock until the timeout.
``threading.Lock.locked()`` observes the holder without taking the lock.
"""
import logging
import os
import signal
import threading
import time

logger = logging.getLogger(__name__)

# Longest wait for an in-flight refresh. Railway's drain window is 45 s, so
# leave a few seconds for the process to actually exit before SIGKILL.
DEFAULT_TIMEOUT_SECONDS = 40.0
POLL_INTERVAL_SECONDS = 0.25
SECOND_SIGNAL_EXIT_CODE = 130


class ShutdownState:
    """
    Shutdown flag plus a SIGTERM handler that waits for the refresh to finish.

    Thread-safe: ``is_shutting_down()`` is read by the refresh scheduler and
    ``refresh_fortnox_token()``, ``begin()`` by the signal handler and the
    watchdog restart path.
    """

    def __init__(
        self,
        is_busy=None,
        *,
        timeout=DEFAULT_TIMEOUT_SECONDS,
        exit_func=os._exit,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        """
        Args:
            is_busy: callable returning True while a token refresh is running
                (``threading.Lock.locked`` in production). ``None`` means
                "nothing to wait for".
            timeout: seconds to wait for the refresh to finish.
            exit_func: called with the exit code (``os._exit`` in production,
                a list-backed fake in tests).
            clock: monotonic clock (tests).
            sleep: sleep function (tests).
        """
        self._is_busy = is_busy
        self._timeout = timeout
        self._exit = exit_func
        self._clock = clock
        self._sleep = sleep
        self._event = threading.Event()
        self._handling = False

    @property
    def timeout(self):
        return self._timeout

    def is_shutting_down(self):
        return self._event.is_set()

    def begin(self):
        """Mark the process as shutting down; no new refresh may start."""
        self._event.set()

    def wait(self, seconds):
        """
        Sleep up to ``seconds``; return True if shutdown started meanwhile.

        Lets the refresh scheduler wake promptly instead of napping through
        the drain window.
        """
        return self._event.wait(seconds)

    def wait_for_idle(self):
        """
        Wait until no refresh is in flight.

        Returns True as soon as the probe says idle, False when the timeout
        expired with a refresh still running.
        """
        if self._is_busy is None:
            return True

        deadline = self._clock() + self._timeout
        while True:
            if not self._is_busy():
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(POLL_INTERVAL_SECONDS)

    def handle_signal(self, signum, frame=None):  # noqa: ARG002 - signal signature
        """SIGTERM handler: drain the refresh, then exit deterministically."""
        if self._handling:
            # A second signal means the operator (or the platform) wants the
            # process gone now. Do not wait for the refresh again.
            logger.warning(
                "🛑 Second %s received - exiting immediately",
                _signal_name(signum),
            )
            self._exit(SECOND_SIGNAL_EXIT_CODE)
            return

        self._handling = True
        self.begin()
        logger.info(
            "🛑 %s received - shutting down (waiting up to %.0fs for an "
            "in-flight token refresh)",
            _signal_name(signum),
            self._timeout,
        )

        if self.wait_for_idle():
            logger.info("✅ No token refresh in flight - exiting cleanly")
        else:
            logger.warning(
                "⚠️  Token refresh still in flight after %.0fs - exiting anyway",
                self._timeout,
            )

        self._exit(0)

    def install(self, signals=(signal.SIGTERM,)):
        """Install the handler for ``signals`` (SIGTERM by default)."""
        for signum in signals:
            signal.signal(signum, self.handle_signal)
        logger.info(
            "🛑 Shutdown handler installed for %s",
            ", ".join(_signal_name(s) for s in signals),
        )


def _signal_name(signum):
    try:
        return signal.Signals(signum).name
    except ValueError:
        return str(signum)
