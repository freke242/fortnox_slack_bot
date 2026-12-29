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
"""
import logging
import os
import sys

logger = logging.getLogger(__name__)

DEFAULT_MODE = "exec"
RESTART_MODES = ("exec", "exit")
MODE_ENV = "WATCHDOG_RESTART_MODE"
CMDLINE_PATH = "/proc/self/cmdline"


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


def restart_process(
    *,
    exec_func=None,
    argv=None,
    cmdline_path=CMDLINE_PATH,
    before_exec=None,
):
    """
    Replace this process image with a fresh copy of the bot.

    On success this never returns. Raises if ``exec`` fails; the caller then
    falls back to a hard exit so the platform can restart the container.

    Args:
        exec_func: callable(path, argv); defaults to ``os.execvp`` so an argv
            without a path (``python``) is still found.
        argv: explicit argv instead of reading /proc.
        cmdline_path: where to read the original command line.
        before_exec: callable run before exec (log flush); injectable for
            tests.
    """
    argv = process_argv(cmdline_path, fallback=argv)
    exec_func = exec_func or os.execvp
    before_exec = before_exec or logging.shutdown

    logger.info(
        "♻️  Re-executing %s for a fresh Socket Mode client", " ".join(argv)
    )
    before_exec()
    exec_func(argv[0], argv)
