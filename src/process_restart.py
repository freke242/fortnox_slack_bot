"""
In-process restart for the Socket Mode watchdog (ticket 023).

A container restart cures the stale-OpenSSL wedge (ticket 021), but it is not
always available: on 2026-12-29 Railway failed to re-attach the production
volume to the replacement container and stopped the deployment even though the
restart policy was ``ALWAYS``. The wedge only needs a fresh *process*, not a
fresh container.

Re-exec replaces the interpreter, all threads and the OpenSSL state without
touching the container, the volume or the platform restart budget. Kept free
of Slack imports so it can be unit tested.

The re-exec is hardened (ticket 025):

* ``os.execv`` with an absolute interpreter path - no ``PATH`` lookup at the
  worst possible moment.
* A budget of 3 re-execs per 30 minutes, carried in the environment across
  ``execv``; beyond that the process exits 42 so a silent exec loop becomes a
  visible crash the platform can act on.
"""
import logging
import os
import sys
import time

logger = logging.getLogger(__name__)

DEFAULT_MODE = "exec"
RESTART_MODES = ("exec", "exit")
MODE_ENV = "WATCHDOG_RESTART_MODE"
CMDLINE_PATH = "/proc/self/cmdline"

EXEC_COUNT_ENV = "WATCHDOG_EXEC_COUNT"
EXEC_LAST_EXEC_ENV = "WATCHDOG_LAST_EXEC_EPOCH"
MAX_EXECS = 3
EXEC_WINDOW_SECONDS = 30 * 60


class ExecBudgetExceeded(RuntimeError):
    """Raised instead of re-executing too often in a short window."""


def restart_mode(value=None):
    """Return ``exec`` (default) or ``exit`` for the watchdog restart."""
    if value is None:
        value = os.environ.get(MODE_ENV)
    value = (value or "").strip().lower()
    if not value:
        return DEFAULT_MODE
    if value not in RESTART_MODES:
        logger.warning(
            "Unknown %s=%r - using %s", MODE_ENV, value, DEFAULT_MODE
        )
        return DEFAULT_MODE
    return value


def process_argv(cmdline_path=CMDLINE_PATH, fallback=None):
    """
    Return the argv that re-creates this process.

    ``/proc/self/cmdline`` holds the exact command line that started the bot
    (``python -m src.bot`` from the entrypoint). That is more reliable than
    rebuilding it from ``sys.argv``: with ``-m``, ``sys.argv[0]`` is the
    module file, not the interpreter invocation.
    """
    if fallback is not None:
        return list(fallback)
    try:
        with open(cmdline_path, "rb") as handle:
            parts = [
                part.decode(errors="replace")
                for part in handle.read().split(b"\0")
                if part
            ]
        if parts:
            return parts
    except OSError:
        pass
    return [sys.executable, "-m", "src.bot"]


def normalized_argv(argv, executable=None):
    """
    Return ``argv`` with an absolute interpreter path in ``argv[0]``.

    ``/proc/self/cmdline`` records ``python`` (no slash) when the entrypoint
    resolved it through ``PATH``. ``os.execv`` does not search ``PATH``, so
    replace it with ``sys.executable`` instead of doing a late lookup.
    """
    executable = executable or sys.executable
    argv = list(argv)
    if not argv:
        return [executable]
    if os.sep not in argv[0]:
        argv[0] = executable
    return argv


def record_exec(environ=None, now=None, *, window=EXEC_WINDOW_SECONDS):
    """
    Count this re-exec in ``environ`` and return the count for the window.

    The environment is inherited across ``execv``, so the next process sees
    the incremented count. The counter resets when the last exec is older than
    ``window`` (a healthy process that wedges again much later gets a fresh
    budget).
    """
    environ = os.environ if environ is None else environ
    now = time.time() if now is None else now

    try:
        count = int(environ.get(EXEC_COUNT_ENV, "0") or 0)
    except (TypeError, ValueError):
        count = 0
    try:
        last = float(environ.get(EXEC_LAST_EXEC_ENV, "0") or 0)
    except (TypeError, ValueError):
        last = 0.0

    if last and (now - last) > window:
        count = 0

    count += 1
    environ[EXEC_COUNT_ENV] = str(count)
    environ[EXEC_LAST_EXEC_ENV] = str(int(now))
    return count


def restart_process(
    *,
    exec_func=None,
    argv=None,
    cmdline_path=CMDLINE_PATH,
    before_exec=None,
    environ=None,
    now=None,
    max_execs=MAX_EXECS,
):
    """
    Replace this process image with a fresh copy of the bot.

    On success this never returns. Raises if ``exec`` fails or if the re-exec
    budget is exhausted; the caller then falls back to a hard exit so the
    platform can restart the container.

    Args:
        exec_func: callable(path, argv); defaults to ``os.execv`` (the argv is
            normalised to an absolute interpreter path first).
        argv: explicit argv instead of reading /proc.
        cmdline_path: where to read the original command line.
        before_exec: callable run before exec (flush logs, close the health
            server); injectable for tests.
        environ: environment mapping to record the exec budget in (defaults to
            ``os.environ``; injectable for tests).
        now: epoch seconds for the budget window (tests).
        max_execs: re-execs allowed inside one window.
    """
    argv = normalized_argv(process_argv(cmdline_path, fallback=argv))
    exec_func = exec_func or os.execv
    before_exec = before_exec or logging.shutdown

    count = record_exec(environ, now)
    if count > max_execs:
        message = (
            f"{count} re-execs within {EXEC_WINDOW_SECONDS // 60} minutes "
            f"(budget {max_execs}); refusing another one"
        )
        logger.critical(
            "🛑 %s - exiting so the platform can restart the container",
            message,
        )
        raise ExecBudgetExceeded(message)

    logger.info(
        "♻️  Re-executing %s for a fresh Socket Mode client (exec %d/%d)",
        " ".join(argv),
        count,
        max_execs,
    )
    before_exec()
    exec_func(argv[0], argv)
