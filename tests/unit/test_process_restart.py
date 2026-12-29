"""Unit tests for the in-process watchdog restart (ticket 023)."""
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


class RestartProcessTests(unittest.TestCase):
    def test_exec_is_called_with_the_original_argv(self):
        calls = []
        path = tempfile.NamedTemporaryFile(delete=False)
        path.write(b"/usr/local/bin/python\x00-m\x00src.bot\x00")
        path.close()
        self.addCleanup(os.unlink, path.name)

        pr.restart_process(
            exec_func=lambda exe, argv: calls.append((exe, argv)),
            cmdline_path=path.name,
            before_exec=lambda: None,
        )

        self.assertEqual(
            calls, [("/usr/local/bin/python", ["/usr/local/bin/python", "-m", "src.bot"])]
        )

    def test_explicit_argv_skips_proc(self):
        calls = []
        pr.restart_process(
            exec_func=lambda exe, argv: calls.append((exe, argv)),
            argv=["/usr/bin/python3", "-m", "src.bot"],
            cmdline_path="/nonexistent",
            before_exec=lambda: None,
        )
        self.assertEqual(calls, [("/usr/bin/python3", ["/usr/bin/python3", "-m", "src.bot"])])

    def test_exec_failure_propagates(self):
        def boom(_exe, _argv):
            raise OSError("exec failed")

        with self.assertRaises(OSError):
            pr.restart_process(
                exec_func=boom,
                argv=["python", "-m", "src.bot"],
                before_exec=lambda: None,
            )


if __name__ == "__main__":
    unittest.main()
