"""Tests of tests/mutation/__main__.py: python3 -m tests.mutation runs the gate."""

import runpy
import sys
import unittest
from unittest import mock

from tests.mutation import gate


class ModuleTest(unittest.TestCase):
    def test_runs_the_gate_with_the_arguments(self):
        with mock.patch.object(gate, "main", return_value=3) as gate_main, mock.patch.object(sys, "argv", ["mutation", "a.py"]):
            with self.assertRaises(SystemExit) as raised:
                runpy.run_module("tests.mutation", run_name="__main__")

        self.assertEqual(raised.exception.code, 3)
        gate_main.assert_called_once_with(["a.py"])

    def test_an_import_runs_nothing(self):
        with mock.patch.object(gate, "main") as gate_main:
            runpy.run_module("tests.mutation.__main__", run_name="tests.mutation.__main__")

        gate_main.assert_not_called()


if __name__ == "__main__":
    unittest.main()
