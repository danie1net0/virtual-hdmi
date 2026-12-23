"""Tests of virtual-monitor.py, the launcher that runs from the project folder."""

import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "virtual-monitor.py"


class LauncherTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("virtual_monitor.session.attach")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_runs_the_terminal_with_the_arguments(self):
        with mock.patch.object(sys, "argv", [str(LAUNCHER), "--apply", "x", "--temp"]), mock.patch("virtual_monitor.cli.main", return_value=5) as cli_main:
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(LAUNCHER), run_name="__main__")

        self.assertEqual(raised.exception.code, 5)
        cli_main.assert_called_once_with(["--apply", "x", "--temp"])

    def test_puts_its_folder_first_on_the_path(self):
        others = [folder for folder in sys.path if Path(folder or ".").resolve() != ROOT]
        with mock.patch.object(sys, "path", others):
            runpy.run_path(str(LAUNCHER), run_name="launcher")
            self.assertEqual(sys.path[0], str(ROOT))


if __name__ == "__main__":
    unittest.main()
