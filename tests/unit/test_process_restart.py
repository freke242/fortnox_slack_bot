"""Unit tests for the in-process watchdog restart (tickets 023 and 025)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from src import process_restart as pr


class RestartModeTests(unittest.TestCase):
    def test_default_is_exec(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(pr.restart_mode(), "exec")

    def test_exit_mode_is_accepted_case_insensitively(self):
        with mock.patch.dict(os.environ, {pr.MODE_ENV: " EXIT "}):
            self.assertEqual(pr.restart_mode(), "exit")

    def test_unknown_mode_falls_back_to_exec(self):
        with mock.patch.dict(os.environ, {pr.MODE_ENV: "reboot"}):
            self.assertEqual(pr.restart_mode(), "exec")

    def test_explicit_value_wins(self):
        with mock.patch.dict(os.environ, {pr.MODE_ENV: "exit"}):
            self.assertEqual(pr.restart_mode("exec"), "exec")


class ProcessArgvTests(unittest.TestCase):
    def _cmdline(self, content):
        handle = tempfile.NamedTemporaryFile(delete=False)
        handle.write(content)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_reads_the_original_command_line(self):
        path = self._cmdline(b"/usr/local/bin/python\x00-m\x00src.bot\x00")
        self.assertEqual(
            pr.process_argv(path), ["/usr/local/bin/python", "-m", "src.bot"]
        )

    def test_falls_back_when_the_file_is_missing(self):
        self.assertEqual(
            pr.process_argv("/nonexistent/cmdline"),
            [sys.executable, "-m", "src.bot"],
        )

    def test_falls_back_when_the_file_is_empty(self):
        path = self._cmdline(b"")
        self.assertEqual(
            pr.process_argv(path), [sys.executable, "-m", "src.bot"]
        )

    def test_explicit_fallback_is_used_as_is(self):
        self.assertEqual(
            pr.process_argv("/nonexistent", fallback=["python", "-m", "x"]),
            ["python", "-m", "x"],
        )


class NormalizedArgvTests(unittest.TestCase):
    def test_bare_interpreter_is_replaced_with_an_absolute_path(self):
        self.assertEqual(
            pr.normalized_argv(
                ["python", "-m", "src.bot"],
                executable="/usr/local/bin/python3",
            ),
            ["/usr/local/bin/python3", "-m", "src.bot"],
        )

    def test_absolute_interpreter_is_kept(self):
        self.assertEqual(
            pr.normalized_argv(["/usr/bin/python3", "-m", "src.bot"]),
            ["/usr/bin/python3", "-m", "src.bot"],
        )

    def test_empty_argv_becomes_the_interpreter(self):
        self.assertEqual(
            pr.normalized_argv([], executable="/x/python"), ["/x/python"]
        )


class RestartProcessTests(unittest.TestCase):
    def _restart(self, **kwargs):
        kwargs.setdefault("environ", {})
        kwargs.setdefault("now", 1000)
        kwargs.setdefault("before_exec", lambda: None)
        kwargs.setdefault("cmdline_path", "/nonexistent")
        return pr.restart_process(**kwargs)

    def test_exec_is_called_with_the_original_argv(self):
        calls = []
        path = tempfile.NamedTemporaryFile(delete=False)
        path.write(b"/usr/local/bin/python\x00-m\x00src.bot\x00")
        path.close()
        self.addCleanup(os.unlink, path.name)

        self._restart(
            exec_func=lambda exe, argv: calls.append((exe, argv)),
            cmdline_path=path.name,
        )

        self.assertEqual(
            calls,
            [("/usr/local/bin/python", ["/usr/local/bin/python", "-m", "src.bot"])],
        )

    def test_explicit_argv_skips_proc(self):
        calls = []
        self._restart(
            exec_func=lambda exe, argv: calls.append((exe, argv)),
            argv=["/usr/bin/python3", "-m", "src.bot"],
        )
        self.assertEqual(
            calls,
            [("/usr/bin/python3", ["/usr/bin/python3", "-m", "src.bot"])],
        )

    def test_before_exec_runs_before_exec(self):
        calls = []

        def before():
            calls.append("before")

        self._restart(
            exec_func=lambda exe, argv: calls.append("exec"),
            argv=["/usr/bin/python3", "-m", "src.bot"],
            before_exec=before,
        )
        self.assertEqual(calls, ["before", "exec"])

    def test_exec_failure_propagates(self):
        def boom(_exe, _argv):
            raise OSError("exec failed")

        with self.assertRaises(OSError):
            self._restart(
                exec_func=boom, argv=["python", "-m", "src.bot"]
            )


class ExecBudgetTests(unittest.TestCase):
    def _restart(self, env, now):
        return pr.restart_process(
            exec_func=lambda exe, argv: None,
            argv=["/usr/bin/python3", "-m", "src.bot"],
            before_exec=lambda: None,
            environ=env,
            now=now,
        )

    def test_three_execs_are_allowed_and_the_fourth_is_refused(self):
        env = {}
        for _ in range(pr.MAX_EXECS):
            self._restart(env, now=1000)

        with self.assertRaises(pr.ExecBudgetExceeded):
            self._restart(env, now=1000)

        self.assertEqual(env[pr.EXEC_COUNT_ENV], str(pr.MAX_EXECS + 1))

    def test_budget_resets_after_the_window(self):
        env = {}
        self._restart(env, now=1000)
        self._restart(env, now=1000)
        self._restart(env, now=1000)
        self.assertEqual(env[pr.EXEC_COUNT_ENV], "3")

        self._restart(env, now=1000 + pr.EXEC_WINDOW_SECONDS + 1)
        self.assertEqual(env[pr.EXEC_COUNT_ENV], "1")

    def test_record_exec_survives_garbage_in_the_environment(self):
        env = {pr.EXEC_COUNT_ENV: "nope", pr.EXEC_LAST_EXEC_ENV: "soon"}
        self.assertEqual(pr.record_exec(env, now=1000), 1)


if __name__ == "__main__":
    unittest.main()
