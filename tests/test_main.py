"""Tests of virtual_monitor/__main__.py: the session first, then the terminal or the window."""

import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests import fake_gi

import virtual_monitor.__main__ as entry


class MainTest(unittest.TestCase):
    def setUp(self):
        fake_gi.install()
        patcher = mock.patch("virtual_monitor.session.attach")
        self.attach = patcher.start()
        self.addCleanup(patcher.stop)

    def test_attaches_to_the_session_first(self):
        with mock.patch("virtual_monitor.cli.main", return_value=0):
            entry.main(["--list"])

        with mock.patch("virtual_monitor.window.run", return_value=0):
            entry.main([])

        self.assertEqual(self.attach.call_count, 2)

    def test_arguments_go_to_cli(self):
        with mock.patch("virtual_monitor.cli.main", return_value=3) as cli_main:
            self.assertEqual(entry.main(["--list"]), 3)

        cli_main.assert_called_once_with(["--list"])

    def test_no_arguments_opens_window(self):
        with mock.patch("virtual_monitor.window.run", return_value=0) as run:
            self.assertEqual(entry.main([]), 0)

        run.assert_called_once_with()

    def test_reads_sys_argv_by_default(self):
        with mock.patch.object(sys, "argv", ["virtual-monitor", "--restore"]), mock.patch(
            "virtual_monitor.cli.main", return_value=0
        ) as cli_main:
            entry.main()

        cli_main.assert_called_once_with(["--restore"])

    def run_script(self, path, command_line_arguments):
        with mock.patch.object(sys, "argv", command_line_arguments), mock.patch("virtual_monitor.cli.main", return_value=5) as cli_main:
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(path), run_name="__main__")

        return raised.exception.code, cli_main

    def test_python_dash_m(self):
        code, cli_main = self.run_script(Path(entry.__file__), ["virtual_monitor", "--list"])
        self.assertEqual(code, 5)
        cli_main.assert_called_once_with(["--list"])


if __name__ == "__main__":
    unittest.main()
